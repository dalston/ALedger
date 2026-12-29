/* Rules "Ask AI": analyze uncategorized transactions
   (current period/account/search scope) for suggested
   NEW rules or additions to existing rules. Proposals
   only: Accept edits the unsaved GUI state; Save diff
   writes the rules file. Heuristic (expert-system)
   proposals are labelled non-AI. Cancel aborts the
   request client-side; nothing is ever auto-written. */
(() => {
  "use strict";
  const btn = document.getElementById("rules-ai");
  const panel = document.getElementById("rules-ai-panel");
  if (!btn || !panel) return;
  const h = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };
  let abort = null, proposals = [];

  function accept(prop) {
    const R = window.hlRules, S = R.state;
    if (prop.kind === "extend" &&
        S.rules[prop.target_index] &&
        S.rules[prop.target_index].account === prop.account) {
      S.rules[prop.target_index].pattern = prop.pattern;
    } else if (!S.rules.some(r =>
        r.pattern.toLowerCase() ===
          prop.pattern.toLowerCase() &&
        r.account === prop.account)) {
      S.rules.push({id: null,
        pattern: prop.kind === "extend" ?
          prop.pattern.split("|").pop() : prop.pattern,
        account: prop.account,
        comment: prop.source === "ai" ?
          "AI-suggested rule" : "Heuristic-suggested rule"});
    }
    proposals = proposals.filter(p => p !== prop);
    R.render(); renderPanel();
    R.toast("Rule added to unsaved changes — Save to write.");
  }

  function renderPanel(note) {
    panel.textContent = "";
    panel.hidden = !proposals.length && !note;
    if (note) panel.append(h("p", "rules-ai-note", note));
    if (!proposals.length) return;
    const head = h("div", "rules-ai-head");
    head.append(h("b", null,
      `Suggested rules (${proposals.length}) — ` +
      "accept into unsaved state, Save writes"));
    const all = h("button", null, "Accept all");
    all.type = "button";
    all.onclick = () => {
      [...proposals].forEach(accept); };
    const dismiss = h("button", null, "Dismiss all");
    dismiss.type = "button";
    dismiss.onclick = () => {
      proposals = []; renderPanel(); };
    head.append(all, dismiss);
    panel.append(head);
    for (const prop of proposals) {
      const card = h("div", "rules-ai-card");
      const title = h("div", "rules-ai-title");
      title.append(
        h("span", "rules-ai-kind",
          prop.kind === "extend" ?
            "Add to existing rule" : "New rule"),
        h("code", null, prop.pattern),
        h("span", null, " → "),
        h("b", null, prop.account +
          (prop.is_new ? " (new account)" : "")));
      card.append(title);
      const meta = [
        prop.source === "ai" ? "AI" :
          "Heuristic (non-AI expert system)",
        prop.confidence != null ?
          Math.round(prop.confidence * 100) + "%" : "",
        `matches ${prop.count} uncategorized`,
        prop.rationale].filter(Boolean).join(" · ");
      card.append(h("p", "rules-ai-meta", meta));
      if (prop.examples?.length)
        card.append(h("p", "rules-ai-examples",
          "e.g. " + prop.examples.join(" · ")));
      for (const warn of prop.warnings || [])
        card.append(h("p", "rules-ai-warn", "⚠ " + warn));
      const actions = h("div", "rules-ai-actions");
      const ok = h("button", "btn-primary", "Accept");
      ok.type = "button";
      ok.onclick = () => accept(prop);
      const no = h("button", null, "Dismiss");
      no.type = "button";
      no.onclick = () => {
        proposals = proposals.filter(p => p !== prop);
        renderPanel(); };
      actions.append(ok, no);
      card.append(actions);
      panel.append(card);
    }
  }

  btn.addEventListener("click", async () => {
    const R = window.hlRules;
    if (!R || !R.editable()) return;
    if (abort) { abort.abort(); return; } /* click = cancel */
    abort = new AbortController();
    const label = btn.textContent;
    btn.textContent = "✦ Asking AI… (click to cancel)";
    renderPanel("Analyzing uncategorized transactions…");
    const q = new URLSearchParams(location.search);
    const body = {
      file: R.state.file,
      rules: R.state.rules.map(r => ({
        id: r.id, pattern: r.pattern,
        account: r.account, comment: r.comment || ""})),
      account: q.getAll("account")};
    for (const k of ["period", "offset", "begin", "end",
                     "month", "range", "search"])
      if (q.get(k)) body[k] = q.get(k);
    try {
      const res = await fetch(
        "/api/rules/ai-suggest" + R.orgQ(), {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify(body),
          signal: abort.signal});
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(
        data.message || data.error || res.status);
      proposals = data.proposals || [];
      const notes = [];
      if (data.ai_error) notes.push(
        `AI unavailable (${data.ai_error.code}): ` +
        `${data.ai_error.message} — showing heuristic ` +
        "(non-AI) suggestions instead.");
      if (!proposals.length) notes.push(
        data.uncategorized ?
          `${data.uncategorized} uncategorized in scope, ` +
          "but no confident rule suggestions." :
          "No uncategorized transactions in the current " +
          "range/filter — nothing to analyze.");
      renderPanel(notes.join(" "));
      if (window.hlToast) hlToast(
        `Ask AI: ${proposals.length} suggested rule(s) ` +
        `from ${data.uncategorized} uncategorized`);
    } catch (err) {
      if (err.name === "AbortError") {
        renderPanel("Ask AI cancelled — nothing changed.");
      } else {
        renderPanel();
        if (window.hlToast)
          hlToast("Ask AI failed: " + err.message, true);
      }
    } finally {
      abort = null;
      btn.textContent = label;
    }
  });
})();
