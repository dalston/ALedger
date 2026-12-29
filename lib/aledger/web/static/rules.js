/* Rules editor: Read-Only view-only; Editing pattern/account/comment/
   priority, diff-first Save, icon actions, Delete prompt/bypass. */ (() => {
  "use strict"; const app = document.getElementById("rules-app"); if (!app) return; const SEARCH_TITLE = "Fuzzy · \"phrase\" · /regex/ · -exclude · $matches";
  const $ = id => document.getElementById(id); const org = document.body.dataset.organization || ""; const canWrite = app.dataset.canWrite === "1";
  const editable = () => canWrite && document.body.classList.contains("editing");   const S = {file: null, files: [], rules: [], original: "[]", origById: {}, accounts: [], descriptions: [], hash: null,
    selected: new Set(), cursor: 0, anchor: null, editing: null, canUndo: false, crossConflicts: [], defaultAccount: "", origOrder: []};
  const matchCache = new Map(); const h = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }; const toast = (msg, err) => window.hlToast ? window.hlToast(msg, err) : ($("rules-status").textContent = msg);
  const api = (method, path, body) => window.hlApi ? window.hlApi(method, path, body) : fetch(path, {method, headers: {"Content-Type": "application/json"},
        body: body === undefined ? undefined : JSON.stringify(body)}).then(async r => { const d = await r.json().catch(() => ({}));
        if (!r.ok) { const e = new Error((d.message || d.error) || r.status); e.data = d; throw e; } return d; }); const orgQ = extra => {
    const q = new URLSearchParams(extra || {}); q.set("organization", org); return "?" + q; };
    const snapshot = () => JSON.stringify(S.rules.map(r => [r.id, r.pattern, r.account, r.comment || ""]));
  const dirty = () => canWrite && snapshot() !== S.original; /* dirty survives Read-Only; Save just hides */
  let lastRuleTerms = []; let gPending = 0; /* search: full query language, $=matches */
  const visible = () => { const box = $("rules-search"); let terms;
    try { terms = window.hlSearch.compileQuery(box.value);
      box.removeAttribute("aria-invalid"); box.title = SEARCH_TITLE; } catch (err) { box.setAttribute("aria-invalid", "true");
      box.title = err.message; terms = lastRuleTerms; }
    lastRuleTerms = terms; return S.rules.map((r, i) => i).filter(i => { const r = S.rules[i];
      return window.hlSearch.textMatches(terms, [r.pattern, r.account,
        r.comment || ""], [[String(matchInfo(r.pattern).count), null]]); }); }; const validAccount = v => /^[A-Za-z0-9][A-Za-z0-9 _-]*(:[A-Za-z0-9][A-Za-z0-9 _-]*)*$/ .test(v || "");
  const validPattern = v => { if (!v?.trim()) return false; if (v.startsWith("re:")) { try { new RegExp(v.slice(3), "i"); return v.length > 3; }
      catch { return false; } } return v.split("|").every(a => a.trim()); }; function matchInfo(pattern) {
    if (matchCache.has(pattern)) return matchCache.get(pattern); let test; if (pattern.startsWith("re:")) {
      try { const re = new RegExp(pattern.slice(3), "i"); test = d => re.test(d); } catch { test = () => false; }
    } else { const alts = pattern.split("|").map(a => a.trim().toLowerCase()).filter(Boolean);
    test = d => alts.some(a => d.toLowerCase().includes(a)); } let count = 0, example = "";
    for (const e of S.descriptions) if (test(e.description)) { count += e.count; example ||= e.description; } const info = {count, example}; matchCache.set(pattern, info); return info;
    } const norm = p => p.trim().toLowerCase().replace(/\s+/g, " "); function conflicts() { const seen = {}, out = []; for (const r of S.rules) { const k = norm(r.pattern);
      if (!k) continue; if (seen[k] && seen[k] !== r.account) out.push({pattern: r.pattern, accounts: [seen[k], r.account]});
      else seen[k] = r.account; } return out; } function fuzzy(query, items) { const q = query.trim().toLowerCase();
    if (!q) return items.slice(0, 12); if (window.hlSearch.isSpecialQuery(query)) {
      try { return items.filter(x => window.hlSearch
        .matchesQuery(query, [x], [])).slice(0, 12); } catch (err) { return []; } }
    const score = item => { const s = item.toLowerCase(), at = s.indexOf(q); if (at === 0) return 0; if (at > 0) return 1 + at / 100; let i = 0;
      for (const c of s) if (c === q[i]) i++; return i === q.length ? 3 : -1; };
      return items.map(x => [score(x), x]).filter(p => p[0] >= 0) .sort((a, b) => a[0] - b[0] || a[1].localeCompare(b[1])) .slice(0, 12).map(p => p[1]);
  } /* Autocomplete for an account input. A typed non-existent
     account is offered as a "new account" entry. */ function attachAutocomplete(input, drop, onPick) {
    let items = [], active = -1; const close = () => { drop.hidden = true; active = -1; }; function open() {
      items = fuzzy(input.value, S.accounts); drop.textContent = ""; const add = (label, badge, value) => {
        const b = h("button", "rules-ac-item", label); b.type = "button";
        if (badge) b.append(h("span", "rules-ac-new", badge));
        b.addEventListener("mousedown", ev => { ev.preventDefault(); onPick(value); close(); });
        drop.append(b); return b; };
        items.forEach((item, i) => { if (i === active) add(item, null, item) .classList.add("active");
        else add(item, null, item); }); const typed = input.value.trim();
        if (typed && !S.accounts.includes(typed) && validAccount(typed)) add(typed, "new account", typed);
      drop.hidden = !drop.children.length; } input.addEventListener("input", () => { active = -1; open();
      });
    input.addEventListener("focus", open); input.addEventListener("blur", () => setTimeout(close, 120));
    return {close, move(d) { if (drop.hidden) return open();
    active = Math.max(-1, Math.min(items.length - 1, active + d)); open();
          }, pickActive() { if (!drop.hidden && active >= 0 && items[active]) { onPick(items[active]);
          close(); return true;
        } return false; }}; } function aiSuggest(descriptions, el, fill, fillEach) {
    /* Multi-select rules: one determination PER rule
       (per_item), listed per rule — never one common
       account. fillEach(i, account) applies that rule's
       own proposal; "Use all individually" applies each. */
    const multi = descriptions.length > 1 && fillEach;
    el.textContent = multi ?
      `Asking AI individually for ${descriptions.length} rules…` :
      "Asking AI…";
    api("POST", "/api/ai/suggest" + orgQ(),
      {descriptions, candidates: S.accounts,
       allow_new: true, per_item: !!multi}) .then(d => {
        el.textContent = "";
        if (multi) {
          const sugs = d.suggestions || [];
          let used = 0;
          sugs.forEach((obj, i) => {
            const s = obj?.suggestion;
            const chip = h("button", "ai-proposal-chip");
            chip.type = "button";
            chip.textContent = s ?
              `${descriptions[i]} → ${s}` +
              (obj.is_new ? " · new" : "") +
              (obj.confidence != null ?
                ` · ${Math.round(obj.confidence * 100)}%` : "") :
              `${descriptions[i]} → no suggestion` +
              (obj?.error ? ` (${obj.error})` : "");
            chip.title = s ?
              "Use this rule's own AI proposal" :
              "No AI proposal for this rule";
            chip.disabled = !s;
            chip.onclick = () => { fillEach(i, s); used++;
              chip.disabled = true; };
            el.append(chip); });
          const all = h("button", null, "Use all individually");
          all.type = "button";
          all.onclick = () => { sugs.forEach((obj, i) => {
              if (obj?.suggestion) fillEach(i, obj.suggestion); });
            el.textContent = ""; };
          const no = h("button", null, "Dismiss");
          no.type = "button"; no.onclick = () => (el.textContent = "");
          el.append(all, no); return; }
        const first = d.suggestions?.[0];
        const obj = d.suggestion && typeof d.suggestion === "object" ? d.suggestion : first;
        const s = (typeof d.suggestion === "string" && d.suggestion) || obj?.suggestion || obj?.category || obj?.account || d.category || d.account;
        if (!s || typeof s !== "string") return (el.textContent = "No AI suggestion.");
        el.append(h("span", null, "AI proposes "), h("b", null, s + (obj?.is_new ? " (new)" : "") + (obj?.confidence != null ? ` · ${Math.round(obj.confidence * 100)}%` : ""))); const use = h("button", null); if (window.hlActionIcon) hlActionIcon(use, "check", "Use AI suggestion");
        use.type = "button"; use.addEventListener("mousedown", e => e.preventDefault());
        use.addEventListener("click", () => {
          fill(s); el.textContent = ""; }); const no = h("button", null); no.type = "button"; if (window.hlActionIcon) hlActionIcon(no, "x", "Dismiss AI suggestion");
        no.onclick = () => (el.textContent = ""); el.append(use, no);
        }) .catch((e) => { el.replaceChildren(); window.hlToast("AI unavailable: " + e.message + (e.hint ? " (" + e.hint + ")" : ""), true); });
  } let relatedSig = "", priorPanel = null;
  function syncRelated() {
    /* Selecting rule(s) dynamically shows the union of
       related transactions in the right-panel Transactions
       tab (current period/account/search scope). Deselect
       restores the prior tab/scope. Signature-guarded so
       render() never refetches the same selection. */
    if (!window.hlRightPanel) return;
    const patterns = [...S.selected].sort((a, b) => a - b)
      .map(i => S.rules[i]?.pattern).filter(Boolean);
    const q = new URLSearchParams(location.search);
    const sig = patterns.join("\n") + "|" +
      ["period", "offset", "begin", "end", "month", "range",
       "search"].map(k => q.get(k) || "").join("|") + "|" +
      q.getAll("account").join(",");
    if (sig === relatedSig) return;
    relatedSig = sig;
    if (!patterns.length) {
      if (priorPanel) {
        const prior = priorPanel; priorPanel = null;
        if (prior.scope) hlRightPanel.open(
          prior.tab || "transactions", prior.scope);
        else document.querySelector(
          `[data-detail-tab="${prior.tab}"]`)?.click();
      }
      return; }
    if (!priorPanel) priorPanel = {
      tab: hlRightPanel.currentTab() || "details",
      scope: hlRightPanel.scope()};
    const label = patterns.length === 1 ?
      `Rule “${patterns[0]}”` : `${patterns.length} rules`;
    hlRightPanel.openTransactions({
      label, rulePatterns: patterns,
      period: q.get("period") || "month",
      offset: q.get("offset") || "",
      begin: q.get("begin") || "", end: q.get("end") || "",
      month: q.get("month") || "",
      range: q.get("range") || "",
      search: q.get("search") || "",
      accounts: q.getAll("account"),
      source: "rules-selection"});
  }
  function render() { const vis = visible(), bad = new Set(conflicts().map(c => norm(c.pattern)));
    S.cursor = Math.max(0, Math.min(S.cursor, vis.length - 1));
    $("rules-list").replaceChildren( ...vis.map((idx, vi) => rowEl(idx, vi, bad)));
    const empty = $("rules-empty"); empty.hidden = vis.length > 0;
    empty.textContent = !S.file ? "No rules files in this " + "organization yet." : !S.rules.length ? `No rules in ${S.file} yet.` : "No rules match the search.";
    const banner = $("rules-banner");
    banner.replaceChildren(...conflicts().concat(S.crossConflicts) .map(c => h("span", "rules-banner-item",
        `Duplicate pattern “${c.pattern}” maps to ` + c.accounts.join(" and ") + (c.file ? ` (also in ${c.file})` : "") + " — first match wins.")));
    banner.hidden = !banner.children.length;
    $("rules-status").textContent = `${S.rules.length} rules · ` + `${vis.length} shown` + (dirty() ? " · unsaved changes" : editable() ? " · saved" : " · read-only");
    if ($("rules-save")) $("rules-save").hidden = !dirty() || !editable();
    if ($("rules-add")) $("rules-add").hidden = !editable();
    if ($("rules-select-mode")) $("rules-select-mode").hidden = !editable();
    if ($("rules-undo")) $("rules-undo").hidden = !editable() || !S.canUndo || dirty();
    if ($("rules-ai")) $("rules-ai").hidden = !editable();
    syncRelated();
    const foot = $("rules-foot"); foot.textContent = "";
    foot.append(document.createTextNode("Unmatched descriptions → expenses:uncategorized (Uncategorized catch-all)"));
    if (S.defaultAccount && S.defaultAccount !== "expenses:uncategorized") foot.append(document.createTextNode(" · rules-file default " + S.defaultAccount + " is ignored on import — change the bare account2 line to silence this"));
    app.classList.toggle("has-selection", S.selected.size > 0);
    if (window.hlSelectAll) hlSelectAll.sync(
      $("rules-select-all"), vis.length,
      vis.filter(i => S.selected.has(i)).length);    if ($("rules-bulk")) { $("rules-bulk").hidden = !editable() || S.selected.size < 2;
    $("rules-bulk-count").textContent = `${S.selected.size} selected`;
    } } const accountLink = (a, t, c) => window.hlAccountLink ? window.hlAccountLink(a, t, c, org) : h("span", c, t);
  function valueCell(idx, field) { const rule = S.rules[idx], edit = editable();
    const cell = h("div", "rules-cell rules-" + field);
    const v = (!edit && field === "account" && rule.account) ? accountLink(rule.account, rule.account, "rules-value account-link") : h(edit ? "button" : "span", "rules-value", rule[field] || "(empty)"); if (edit) {
      v.type = "button"; v.title = "Edit " + field; v.onclick = () => editCell(idx, field, cell);
      v.addEventListener("focus", () => { const vi = visible().indexOf(idx);
      if (vi >= 0 && vi !== S.cursor) { S.cursor = vi; render(); } }); } cell.append(v);
      if (field === "account" && rule.account && edit) cell.append(accountLink(rule.account, "↗", "account-link rules-account-link"));
      if (field === "account" && rule.account && !S.accounts.includes(rule.account)) cell.append(h("span", "rules-new-badge", "new account"));
    if (field === "pattern" && (rule.comment || edit)) {
      const c = h(edit ? "button" : "span", "rules-comment", rule.comment || "Add comment…");
      if (edit) { c.type = "button"; c.title = "Edit comment";
        c.onclick = () => editCell(idx, "comment", cell); } cell.append(c); } return cell; }
function rowEl(idx, vi, bad) { const rule = S.rules[idx], row = h("div", "rules-row");
    row.setAttribute("role", "option"); row.dataset.idx = idx;
    row.tabIndex = vi === S.cursor ? 0 : -1; /* roving */
    row.setAttribute("aria-selected", S.selected.has(idx));
    row.classList.toggle("selected", S.selected.has(idx)); row.classList.toggle("cursor", vi === S.cursor);
    row.classList.toggle("conflict", bad.has(norm(rule.pattern))); const check = h("input", "rules-check");
    check.type = "checkbox"; check.checked = S.selected.has(idx);
    check.setAttribute("aria-label", `Select rule ${rule.pattern}`);
    check.onchange = () => toggleSelect(idx, check.checked); const info = matchInfo(rule.pattern);
    const match = h("div", "rules-match" + (info.count ? "" : " none"));
    match.title = "Derived from the journal; not editable";
    match.append(h("b", null, info.count ? `×${info.count}` : "no matches"));
    if (info.example) match.append(h("span", "rules-example", info.example));
    const actions = h("div", "rules-actions");
    if (editable()) for (const [glyph, label, fn] of [ ["↑", "Move rule up — higher priority (Alt+↑)", () => moveRule(idx, -1)],
        ["↓", "Move rule down — lower priority (Alt+↓)", () => moveRule(idx, 1)],
        ["⧉", "Duplicate rule (D)", () => duplicate(idx)],
        ["✕", "Delete rule (Delete; Alt+Shift+Delete skips the prompt)", () => deleteRows([idx])]]) { const b = h("button", "icon-btn", glyph);
        b.type = "button"; b.dataset.tip = label;
      b.setAttribute("aria-label", label); b.onclick = fn; actions.append(b);
      } row.append(check, valueCell(idx, "pattern"), valueCell(idx, "account"), match, actions);
      row.addEventListener("click", ev => { if (ev.target.closest("button,input,a")) return;
      S.cursor = vi; if (ev.ctrlKey || ev.metaKey) return toggleSelect(idx);
      if (ev.shiftKey && S.anchor != null) selectRange(S.anchor, idx);
      else { S.selected = new Set([idx]); S.anchor = idx; } render(); }); let timer = null;
      /* long-press: touch multi-select */ row.addEventListener("pointerdown", ev => {
      if (ev.pointerType !== "touch" || !editable()) return;
      timer = setTimeout(() => { app.classList.add("select-mode");
        $("rules-select-mode")?.setAttribute("aria-pressed", "true"); toggleSelect(idx, true); }, 550);
    });
    for (const t of ["pointerup", "pointermove", "pointercancel"]) row.addEventListener(t, () => clearTimeout(timer));
    return row; } function toggleSelect(idx, force) { const on = force ?? !S.selected.has(idx);
    on ? S.selected.add(idx) : S.selected.delete(idx);
    S.anchor = idx; render(); } function selectRange(a, b) { const vis = visible();
    const [lo, hi] = [vis.indexOf(a), vis.indexOf(b)] .sort((x, y) => x - y);
    S.selected = new Set(vis.slice(lo, hi + 1));
    } function editCell(idx, field, cell) { if (!editable() || S.editing) return;
    const rule = S.rules[idx]; S.editing = {idx, field}; cell.textContent = "";
    const wrap = h("span", "rules-ac-wrap");
    const input = h("input", "rules-edit"); input.type = "text"; input.value = rule[field];
    input.setAttribute("aria-label", field[0].toUpperCase() + field.slice(1)); wrap.append(input);
      const proposal = h("span", "rules-proposal"); let ac = null, done = false;
    const valid = v => field === "account" ? validAccount(v) : field === "comment" ? v.length <= 500 : validPattern(v);
    function finish(commit) { if (done) return; done = true; S.editing = null;
    const value = input.value.trim(); if (commit && valid(value)) { rule[field] = value; render();
      if (field === "pattern" && !rule.account) {
          const row = $("rules-list").children[ visible().indexOf(idx)];
          if (row) return editCell(idx, "account", row.querySelector(".rules-account"));
            } } else { if (rule.id == null && !rule.pattern && !rule.account) {
          S.rules.splice(idx, 1); /* abandoned new row */ S.selected.delete(idx); } render();
          } const row = $("rules-list").children[visible().indexOf(idx)];
      row?.querySelector(field === "account" ? ".rules-account .rules-value" : ".rules-pattern .rules-value")?.focus();
    } if (field === "account") { const drop = h("span", "rules-ac"); drop.hidden = true;
    ac = attachAutocomplete(input, drop, picked => {
        input.value = picked; finish(true); }); const ai = h("button", "rules-ai-btn");
      ai.type = "button"; if (window.hlActionIcon) hlActionIcon(ai, "ai", "AI Suggestion (Alt+I) — proposal only");
      ai.addEventListener("mousedown", e => e.preventDefault());
      ai.onclick = () => aiSuggest( [matchInfo(rule.pattern).example || rule.pattern], proposal, s => { input.value = s;
      input.focus(); });
      wrap.append(drop, ai); } cell.append(wrap, proposal); input.addEventListener("keydown", ev => {
      if (ev.key === "Enter") { ev.preventDefault(); if (ac?.pickActive()) return;
      if (!valid(input.value.trim())) { input.classList.add("invalid");
          return toast("Invalid " + field, true);
        } finish(true); } else if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation();
        finish(false); } else if (ac && ev.key.startsWith("Arrow")) { ev.preventDefault();
      ac.move(ev.key === "ArrowDown" ? 1 : -1);
      } else if (ev.key === "Tab") { ev.preventDefault();
        if (!valid(input.value.trim())) {
          input.classList.add("invalid");
          return toast("Invalid " + field, true); }
        /* Tab moves field-to-field: pattern -> account ->
           comment -> next row pattern (Shift+Tab reverse). */
        const order = ["pattern", "account", "comment"];
        let at = order.indexOf(field) + (ev.shiftKey ? -1 : 1);
        let rowIdx = idx;
        if (at >= order.length) { at = 0; rowIdx = idx + 1; }
        if (at < 0) { at = order.length - 1; rowIdx = idx - 1; }
        const nextField = order[at];
        finish(true);
        if (S.rules[rowIdx]) {
          S.cursor = visible().indexOf(rowIdx);
          const row = $("rules-list").children[S.cursor];
          const cellEl = row?.querySelector(
            nextField === "account" ? ".rules-account" :
            ".rules-pattern");
          if (cellEl) editCell(rowIdx, nextField, cellEl);
        } } });
      input.addEventListener("input", () => input.classList.remove("invalid"));
    input.addEventListener("blur", () => setTimeout(() => { if (!done && document.activeElement !== input) finish(valid(input.value.trim()));
    }, 150)); input.focus(); input.select(); } function moveRule(idx, dir) { if (!editable()) return;
    const j = idx + dir; if (j < 0 || j >= S.rules.length) return;
    [S.rules[idx], S.rules[j]] = [S.rules[j], S.rules[idx]];
    S.cursor = visible().indexOf(j); S.selected = new Set([j]);
    render(); toast("Priority changed — first match wins. Save to write.");
    $("rules-list").children[S.cursor]?.focus();
  } function duplicate(idx) { if (!editable()) return; const r = S.rules[idx];
    S.rules.splice(idx + 1, 0, {id: null, pattern: r.pattern, account: r.account, comment: r.comment || ""});
    S.cursor = visible().indexOf(idx + 1); render(); toast("Duplicated — edit the copy, then Save.");
  } function deleteRows(idxs, bypass) { if (!editable() || !idxs.length) return;
    const go = () => { [...idxs].sort((a, b) => b - a).forEach(i => S.rules.splice(i, 1));
      S.selected.clear(); S.anchor = null; render(); };
    if (bypass || !window.hlConfirmDelete) return go();
    const what = idxs.length === 1 ? `Delete rule "${S.rules[idxs[0]].pattern}"? (unsaved until Save; diff + undo apply)` : `Delete ${idxs.length} rules? (unsaved until Save; diff + undo apply)`;
    hlConfirmDelete(what).then(yes => { if (yes) go(); }); } function addRule() { if (!editable()) return; $("rules-search").value = "";
    S.rules.push({id: null, pattern: "", account: "", comment: ""}); const idx = S.rules.length - 1;
    S.cursor = idx; S.selected = new Set([idx]); S.anchor = idx; render();
    const row = $("rules-list").children[idx];
    if (row) editCell(idx, "pattern", row.querySelector(".rules-pattern"));
    row?.scrollIntoView({block: "nearest"});
  } function diff() { const added = [], removed = [], changed = [], kept = new Set();
  for (const r of S.rules) {
      const orig = r.id != null && S.origById[r.id]; if (!orig) added.push(r); else { kept.add(r.id);
        if (orig.pattern !== r.pattern || orig.account !== r.account || (orig.comment || "") !== (r.comment || "")) changed.push({from: orig, to: r});
      } } for (const [id, r] of Object.entries(S.origById)) if (!kept.has(Number(id))) removed.push(r);
    const ids = S.rules.filter(r => r.id != null).map(r => r.id);
    return {added, removed, changed, reordered: JSON.stringify(ids) !== JSON.stringify(S.origOrder.filter(id => ids.includes(id)))};
    } function openDiff() { if (!editable()) return toast("Read-only — switch to Editing to save.", true); if (!dirty()) return toast("No unsaved changes.");
    const d = diff(), conf = conflicts(), body = $("rules-diff-body"); body.textContent = "";
    body.append(h("p", "rules-diff-counts",
      `${d.changed.length} changed · ${d.added.length} added · ` + `${d.removed.length} removed`));
    const list = h("ul", "rules-diff-list"); const item = (kind, text) => { const li = h("li");
    li.append(h("span", `kind ${kind}`, kind),
        document.createTextNode(text)); list.append(li); };
        d.changed.forEach(c => item("changed", `${c.to.pattern}: ${c.from.account} → ${c.to.account}` + (c.from.pattern !== c.to.pattern ? ` (pattern was ${c.from.pattern})` : "") + ((c.from.comment || "") !== (c.to.comment || "") ? ` (comment: ${c.to.comment || "—"})` : "")));
    if (d.reordered) item("changed", "Priority order changed (first match wins)");
    d.added.forEach(r => item("added", `${r.pattern} → ${r.account}`));
    d.removed.forEach(r => item("removed", `${r.pattern} → ${r.account}`)); body.append(list);
      if (conf.length) body.append(h("p", "rules-diff-warn",
      `⚠ ${conf.length} duplicate pattern(s) map to different ` +
      "accounts; first match wins at import."));
    $("rules-diff-confirm").textContent = conf.length ? "Save anyway" : "Save";
    $("rules-diff").hidden = false;
    $("rules-diff-confirm").focus(); } const closeDiff = () => { $("rules-diff").hidden = true;
    const save = $("rules-save");
    if (save && !save.hidden) save.focus(); }; function save() { if (!editable()) return; api("POST", "/api/rules/save" + orgQ(), {
      file: S.file, base_hash: S.hash, confirm_conflicts: conflicts().length > 0, rules: S.rules.map(r => ({id: r.id, pattern: r.pattern,
        account: r.account, comment: r.comment || ""}))}) .then(data => { closeDiff(); adopt(data);
        toast(`Saved ${S.file}. Undo is available.`);
      }) .catch(e => { toast(e.message || "Save failed", true); if (e.data?.code === "stale") closeDiff();
      });
      } function adopt(data) { Object.assign(S, {file: data.file, files: data.files || S.files, rules: data.rules || [],
      accounts: data.accounts || data.categories || [], descriptions: data.descriptions || [], hash: data.hash, canUndo: !!data.can_undo,
      crossConflicts: data.cross_file_conflicts || [], defaultAccount: data.default_account || "",
      origById: {}, selected: new Set(), anchor: null, cursor: 0});
      S.origOrder = S.rules.map(r => r.id); S.rules.forEach(r => (S.origById[r.id] =
        {pattern: r.pattern, account: r.account, comment: r.comment || ""}));
    S.original = snapshot(); matchCache.clear(); $("rules-file").replaceChildren(...S.files.map(f => {
      const o = h("option", null, f.file + (f.rules == null ? " (does not parse)" : ` (${f.rules})`));
      o.value = f.file; o.selected = f.file === S.file; return o; }));
      if (S.file) { try { localStorage.setItem( `aledger-rules-file:${org}`, S.file); } catch {}
      const q = new URLSearchParams(location.search); q.set("file", S.file); history.replaceState(null, "",
        `${location.pathname}?${q}`); } render();
        } const load = file => api("GET", "/api/rules" + orgQ(file ? {file} : {})) .then(adopt) .catch(e => file ? load(null) : toast(e.message || "Could not load rules", true));
  const guardLeave = () => !dirty() || confirm( "Unsaved rule changes will be lost. Leave anyway?");
  $("rules-search").addEventListener("input", () => { S.cursor = 0; render(); });
  $("rules-select-all")?.addEventListener("change", ev => {
    /* Visible (search-filtered) rules only; hidden selections
       are untouched. Selection works in Read-Only too;
       bulk actions stay Editing-gated in render(). */
    const vis = visible();
    vis.forEach(i => ev.target.checked ?
      S.selected.add(i) : S.selected.delete(i));
    if (vis.length) S.anchor = vis[0];
    render(); });
  $("rules-file").addEventListener("change", ev => {
    if (!guardLeave()) return (ev.target.value = S.file); load(ev.target.value); });
    if ($("rules-save")) $("rules-save").onclick = openDiff;
  if ($("rules-add")) $("rules-add").onclick = addRule;
  if ($("rules-select-mode")) $("rules-select-mode").onclick = ev => {
      const on = app.classList.toggle("select-mode"); ev.currentTarget.setAttribute("aria-pressed", on);
      if (!on) { S.selected.clear(); render(); } };
      if ($("rules-undo")) $("rules-undo").onclick = () => { if (!editable()) return; api("POST", "/api/rules/undo" + orgQ(), {file: S.file}) .then(data => {
        adopt(data); toast("Restored the pre-save backup.");
        }) .catch(e => toast(e.message || "Undo failed", true)); };
  $("rules-diff-cancel").onclick = closeDiff; $("rules-diff-confirm").onclick = save;
  $("rules-diff").addEventListener("click", ev => {
    if (ev.target === ev.currentTarget) closeDiff(); });
    if ($("rules-bulk")) { const bulkInput = $("rules-bulk-account");
    const bulkAc = attachAutocomplete(bulkInput, $("rules-bulk-ac"), picked => (bulkInput.value = picked));
    bulkInput.addEventListener("keydown", ev => { if (ev.key.startsWith("Arrow")) { ev.preventDefault();
        bulkAc.move(ev.key === "ArrowDown" ? 1 : -1); } else if (ev.key === "Enter") { ev.preventDefault();
        if (!bulkAc.pickActive()) $("rules-bulk-apply").click(); } });
        $("rules-bulk-apply").onclick = () => { if (!editable()) return;
      const value = bulkInput.value.trim();
      if (!validAccount(value)) return toast("Invalid account", true);
      S.selected.forEach(i => (S.rules[i].account = value)); render();
      toast(`Account set on ${S.selected.size} rules — ` + "Save to write."); };
    if (window.hlActionIcon && $("rules-bulk-ai")) hlActionIcon($("rules-bulk-ai"), "ai", "AI Suggestion for selected rules (I) — proposal only");
    $("rules-bulk-ai").onclick = () => { const idxs = [...S.selected];
      aiSuggest(idxs.map(i => matchInfo(S.rules[i].pattern).example || S.rules[i].pattern),
        $("rules-bulk-proposal"),
        s => { bulkInput.value = s; bulkInput.focus(); },
        (i, s) => { S.rules[idxs[i]].account = s; render();
          toast("AI account set on that rule — Save to write."); }); };
      $("rules-bulk-clear").onclick = () => { S.selected.clear(); render(); }; }
  /* Unsaved guards: nav, org switch, tab close. */ document.addEventListener("click", ev => { if (ev.target.closest?.("a.nav-btn") && !guardLeave()) ev.preventDefault();
  }, true); document.addEventListener("aledger:org-switch", ev => { if (!guardLeave()) ev.preventDefault(); }); addEventListener("beforeunload", ev => { if (dirty()) { ev.preventDefault();
    ev.returnValue = ""; }
  });
  /* Keyboard capture: handled keys stopPropagation; typing guarded. */ document.addEventListener("keydown", ev => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "s") { ev.preventDefault();
    ev.stopPropagation();
      if (editable()) openDiff(); return; } if (!$("rules-diff").hidden) { if (ev.key === "Escape") {
        ev.preventDefault(); ev.stopPropagation(); closeDiff(); } return;
        } const tag = (ev.target.tagName || "").toLowerCase();
    if (["input", "textarea", "select"].includes(tag) || ev.target.isContentEditable) return;
    const vis = visible(); const handled = () => { ev.preventDefault(); ev.stopPropagation(); };
    if (window.hlKeys?.isSpaceToggle(ev) && vis.length &&
        !ev.target.closest("button,a")) { handled(); toggleSelect(vis[S.cursor]);
      $("rules-list").children[S.cursor]?.focus(); return; } const move = d => { handled();
      if (ev.shiftKey) { S.anchor ??= vis[S.cursor];
      S.cursor = Math.max(0, Math.min(vis.length - 1, S.cursor + d));
      selectRange(S.anchor, vis[S.cursor]);
          } else S.cursor = Math.max(0, Math.min(vis.length - 1, S.cursor + d));
      render(); $("rules-list").children[S.cursor]?.scrollIntoView({block: "nearest"});
    }; if (window.hlKeys?.isBypassDelete(ev) && editable()) { handled(); deleteRows(S.selected.size ? [...S.selected] : [vis[S.cursor]], true);
    } else if (ev.altKey && ["ArrowUp", "ArrowDown"].includes(ev.key) && editable() && vis.length) { handled(); moveRule(vis[S.cursor], ev.key === "ArrowUp" ? -1 : 1);
    } else if ((ev.key === "d" || ev.key === "D") && !ev.ctrlKey && !ev.metaKey && editable() && vis.length && !ev.target.closest("button,a")) { handled(); duplicate(vis[S.cursor]);
    } else if ((ev.key === "i" || ev.key === "I") && !ev.ctrlKey && !ev.metaKey && editable() && S.selected.size >= 2 && $("rules-bulk-ai")) { handled(); $("rules-bulk-ai").click();
    } else if (ev.key === "/") { handled(); $("rules-search").focus();
    } else if (window.hlKeys?.listNav(ev)) {
      /* ↑/↓ PgUp/PgDn Home/End j/k gg/G Ctrl+D/U/F/B.
         Never while typing (guarded above); Shift+arrow/
         page extends selection; clamp, never wrap. */
      const nav = hlKeys.listNav(ev); handled();
      const rowH = ($("rules-list").children[S.cursor]
        ?.getBoundingClientRect().height || 48) + 6;
      const viewH = document.getElementById("content")
        ?.clientHeight || innerHeight;
      if (nav.kind === "g") {
        if (gPending) { clearTimeout(gPending); gPending = 0;
          move(-vis.length); }
        else gPending = setTimeout(() => (gPending = 0), 600);
      } else if (nav.kind === "top") move(-vis.length);
      else if (nav.kind === "bottom") move(vis.length);
      else if (nav.kind === "page")
        move(nav.dir * hlKeys.pageStep(viewH, rowH, nav.half));
      else move(nav.delta);
    }
    else if (ev.key === "Enter" && editable() && !ev.target.closest("button,a")) {
      handled(); const idx = vis[S.cursor], row = $("rules-list").children[S.cursor];
      if (idx != null && row) { const field = S.rules[idx].account ? "account" : "pattern";
        editCell(idx, field, row.querySelector( field === "account" ? ".rules-account" : ".rules-pattern"));
      } } else if (["Delete", "Backspace"].includes(ev.key) && editable() && !ev.target.closest("button,a")) {
      handled(); deleteRows(S.selected.size ? [...S.selected] : [vis[S.cursor]]);
      } else if (ev.key === "Escape" && (S.selected.size || $("rules-search").value)) {
      handled(); S.selected.clear(); $("rules-search").value = ""; render(); } }, true);
  document.addEventListener("aledger-edit-mode", () => render()); let remembered = null;
  try { remembered = new URLSearchParams(location.search).get("file") || localStorage.getItem(`aledger-rules-file:${org}`); } catch {}
  window.hlRules = {state: S, render, api, orgQ, editable,
    toast, validAccount, validPattern, matchInfo};
  load(remembered); })();
