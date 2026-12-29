/* Assign rapid-assign queue (view 5). Full-width list is
   the queue (highlighted row = current; no duplicate
   selected-transaction card); POST /api/assign,
   /api/assign/tag, /api/entry/undo; Ask AI via
   ai-assign.js (selected entries determined individually).
   Row delete is deliberately omitted here (Transactions
   owns Delete). DOM text via textContent only. */
(function () { "use strict"; var root = document.getElementById("assign-view");
  if (!root || document.body.dataset.view !== "assign") return;
  var A = window.hlApp || {}, org = A.org || ""; var canWrite = root.dataset.canWrite === "1";
  var toast = A.toast || function () {}; function $(id) { return document.getElementById(id); }
  var state = {queue: [], total: 0}; try { state = JSON.parse($("assign-data").textContent); }
  catch (e) { /* server list still shows; JS stays inert */ }
  var queue = state.queue || [], total = state.total || queue.length;
  var cursor = 0, selected = {}, visual = -1, lastAssigned = null;
  var aiProposals = [], aiDescriptions = {}, aiRunning = false;
  var doneCount = Math.max(0, total - queue.length);
  function current() { return queue[cursor] || null; } function el(tag, cls, text) {
    var n = document.createElement(tag); if (cls) n.className = cls;
    if (text != null) n.textContent = text; return n; } function rows() {
    return Array.prototype.slice.call( document.querySelectorAll(".assign-row")); }
  function selectedIndexes() { return Object.keys(selected).filter(function (k) {
      return selected[k]; }).map(Number); } function progress() { var p = $("assign-progress");
    if (p) p.textContent = (queue.length ? doneCount + cursor + 1
      : total) + " of " + total + " · " + queue.length + " remaining";
    var c = $("assign-selected-count"), nsel = selectedIndexes().length;
    if (c) c.textContent = nsel + " selected";
    var acc = $("assign-accept");
    if (acc) acc.textContent = nsel > 1 ?
      "✓ Assign " + nsel + " selected" : "✓ Accept";
    var aiBtn = $("assign-ai");
    if (aiBtn && !aiRunning) {
      aiBtn.textContent = nsel > 1 ?
        "✦ Ask AI " + nsel + " selected" : "✦ Ask AI";
      aiBtn.title = nsel > 1 ?
        "Ask AI — determine each selected entry individually " +
        "(Shift+I); applies per entry at 60%+ / 80%+ new, " +
        "one Undo, cancellable" :
        "Ask AI — auto-assign account (Shift+I)"; }
    if (window.hlSelectAll) hlSelectAll.sync(
      $("assign-select-all"), queue.length,
      queue.filter(function (t) {
        return selected[t.index]; }).length);
    var head = $("assign-select-all");
    if (head && !canWrite) head.disabled = true; }
  function renderCurrent() {
    /* Highlighted row is the queue current; suggestion,
       proposals, note state, and progress live in the
       floating top bar. No duplicate card to update. */
    var item = current();
    if (!item) {
      var list = $("assign-list");
      if (list && !list.querySelector(".assign-empty"))
        list.replaceChildren(el("li", "empty assign-empty",
          "Queue clear 🎉 — nothing left to assign " +
          "for this filter."));
      $("assign-account").value = "";
      $("assign-suggestion").textContent = "";
      if (window.hlAiAssign) hlAiAssign.renderProposals(
        $("assign-ai-proposal"), aiProposals, aiDescriptions,
        function () {});
      progress(); return; }
    var sug = item.suggestion || {};
    $("assign-account").value = sug.account || item.account || ""; var meta = [sug.source,
      sug.confidence != null ? Math.round(sug.confidence * 100) + "%" : "",
      sug.is_new ? "new account" : "", sug.rationale] .filter(Boolean).join(" · ");
    $("assign-suggestion").textContent = sug.account ?
      "Suggested: " + sug.account + (meta ? " — " + meta : "") : "";
    if (window.hlAiAssign) hlAiAssign.renderProposals(
      $("assign-ai-proposal"), aiProposals, aiDescriptions,
      function (prop) {
        var at = queue.findIndex(function (t) {
          return Number(t.index) === Number(prop.index); });
        if (at >= 0) cursor = at;
        renderCurrent();
        $("assign-account").value = prop.account;
        $("assign-account").focus(); });
    var nb = $("assign-note");
    if (nb) { nb.classList.toggle("has-note", !!item.note);
      nb.setAttribute("data-tip", item.note || "Add note (Shift+N)");
      nb.setAttribute("aria-label", item.note ?
        "Note (Shift+N): " + item.note : "Add note (Shift+N)"); }
    rows().forEach(function (r, i) {
      r.classList.toggle("cursor", i === cursor); r.setAttribute("aria-selected",
        selected[r.dataset.index] ? "true" : "false"); var box = r.querySelector(".assign-select");
      if (box) box.checked = !!selected[r.dataset.index];
      if (i === cursor) r.scrollIntoView({block: "nearest"}); }); progress(); }
  function moveTo(target) { if (!queue.length) return;
    /* Clamp, never wrap: gg/G/Home/End land on the ends. */
    cursor = Math.max(0, Math.min(queue.length - 1, target));
    if (visual >= 0) { /* extend visual range */
      var lo = Math.min(visual, cursor), hi = Math.max(visual, cursor);
      queue.forEach(function (t, i) { selected[t.index] = i >= lo && i <= hi; }); } renderCurrent(); }
  function move(delta) { moveTo(cursor + delta); }
  function pageSize(half) {
    /* Page = rows visible in the centre panel viewport. */
    var row = rows()[cursor] || rows()[0];
    var view = document.getElementById("content");
    var vh = view ? view.clientHeight : window.innerHeight;
    var rh = row ? row.getBoundingClientRect().height + 6 : 48;
    return window.hlKeys ? hlKeys.pageStep(vh, rh, half)
      : Math.max(1, Math.floor(vh / rh) || 10); }
  var gPending = 0; /* gg sequence timer id */
  function guard() { if (canWrite) return true; toast("Read-only: viewer role", true); return false;
  }
  function dropItem(index) { var at = queue.findIndex(function (t) {
      return String(t.index) === String(index); }); if (at < 0) return; lastAssigned = queue[at];
    queue.splice(at, 1); delete selected[index]; doneCount++;
    var row = rows()[at]; if (row) row.remove();
    if (cursor >= queue.length) cursor = Math.max(0, queue.length - 1); renderCurrent(); }
  function assignOne(index, account, learn) {
    return A.api("POST", "/api/assign", {organization: org,
      index: Number(index), account: account, learn_rule: !!learn}); } function accept() {
    if (!guard() || !current()) return; var account = $("assign-account").value.trim();
    if (!account) { toast("Pick an account first", true); $("assign-account").focus(); return; }
    var item = current(), indexes = selectedIndexes();
    if (!indexes.length) indexes = [Number(item.index)];
    var learn = indexes.length === 1 && $("assign-learn").checked;
    var tmpTags = {};
    queue.forEach(function (t) { if (selected[t.index])
      t.tags.forEach(function (x) {
        if (x.indexOf("tmp-") === 0) tmpTags[x] = true; }); });
    var chain = Promise.resolve(), failed = 0, learned = false;
    indexes.slice().forEach(function (index) {
      chain = chain.then(function () {
        return assignOne(index, account, learn)
          .then(function (data) {
            if (data && data.rule_saved) learned = true;
            dropItem(index); })
          .catch(function () { failed++; }); }); });
    chain.then(function () {
      toast("Assigned " + (indexes.length - failed) + " to " +
        account + (learned ? " · rule learned" : "") +
        (failed ? " · " + failed + " failed" : ""), !!failed);
      root.classList.remove("assign-flash");
      void root.offsetWidth; root.classList.add("assign-flash");
      delete snapshots["assign-account"];
      var tags = Object.keys(tmpTags);
      if (indexes.length > 1 && tags.length && !failed &&
          confirm("Remove temp tag(s) " + tags.join(", ") +
                  " from the assigned rows?"))
        tags.forEach(function (tag) {
          A.api("POST", "/api/assign/tag", {organization: org,
            indexes: indexes, tag: tag, mode: "remove"})
            .catch(function (e) { toast(e.message, true); }); });
      }); } function skip() {
    if (queue.length > 1) move(1); else toast("Nothing to skip to"); } function undo() {
    if (!guard()) return; A.api("POST", "/api/entry/undo", {organization: org}) .then(function () {
        toast("Undone"); lastAssigned = null; location.reload();
      }).catch(function (e) { toast(e.message, true); }); }   function aiSuggest() {
    /* Multi-select: EVERY selected entry is determined
       individually (never one account forced on all);
       no selection = current entry, as before. */
    if (!current() || !guard() || aiRunning) return;
    var indexes = selectedIndexes();
    if (!indexes.length) indexes = [Number(current().index)];
    aiDescriptions = {};
    queue.forEach(function (t) {
      aiDescriptions[t.index] = t.description; });
    aiProposals = [];
    aiRunning = true;
    var btn = $("assign-ai");
    if (btn) btn.disabled = true;
    var run = window.hlAiAssign ? hlAiAssign.run(indexes, {
      onProgress: function (done, total) {
        if (btn) btn.textContent =
          "✦ Ask AI " + done + "/" + total; }})
      : Promise.reject(new Error("AI runner unavailable"));
    run.then(function (d) {
      aiRunning = false;
      if (btn) btn.disabled = !canWrite;
      aiProposals = d.proposals || [];
      (d.assigned || []).forEach(function (a) {
        dropItem(a.index); });
      if (indexes.length === 1 && aiProposals.length === 1)
        $("assign-account").value = aiProposals[0].account;
      renderCurrent();
      root.classList.remove("assign-flash");
      void root.offsetWidth; root.classList.add("assign-flash");
    }).catch(function () {
      aiRunning = false;
      if (btn) btn.disabled = !canWrite;
      renderCurrent(); }); }
  /* Quick tags: recent (localStorage, per org) + server tmp-. */
  var RECENT_KEY = "aledger-quick-tags:" + org; function recentTags() {
    try { return JSON.parse(localStorage.getItem(RECENT_KEY)) || []; } catch (e) { return []; } }
  function renderQuickChips() { var wrap = $("assign-quick-chips"); if (!wrap) return;
    var seen = {}, tags = []; Array.prototype.forEach.call(wrap.children, function (b) {
      seen[b.dataset.quickTag] = true; tags.push(b.dataset.quickTag); });
    recentTags().forEach(function (t) { if (!seen[t]) tags.unshift(t); }); wrap.replaceChildren();
    tags.forEach(function (t) { var b = el("button", "assign-quick-chip", t);
      b.type = "button"; b.dataset.quickTag = t; b.disabled = !canWrite;
      b.title = "Tag current / selected as " + t; wrap.append(b); }); } function rememberTag(tag) {
    var list = [tag].concat(recentTags().filter(function (t) { return t !== tag; })).slice(0, 8);
    try { localStorage.setItem(RECENT_KEY, JSON.stringify(list)); } catch (e) {} renderQuickChips();
  }
  function applyTag(tag) { if (!guard()) return; tag = (tag || "").trim();
    if (!tag) { toast("Type a tag first", true); $("assign-tag-input").focus(); return; }
    var indexes = selectedIndexes();
    if (!indexes.length && current()) indexes = [Number(current().index)];
    if (!indexes.length) { toast("Nothing to tag", true); return; }
    A.api("POST", "/api/assign/tag", {organization: org, indexes: indexes, tag: tag, mode: "add"})
      .then(function () { toast("Tagged " + indexes.length + " as " + tag); rememberTag(tag);
        queue.forEach(function (t) { if (indexes.indexOf(Number(t.index)) >= 0 &&
              t.tags.indexOf(tag) < 0) t.tags.push(tag); }); renderCurrent();
      }).catch(function (e) { toast(e.message, true); }); } function selectTagged(tag) {
    tag = (tag || $("assign-tag-input").value || "").trim();
    if (!tag) { toast("Type or pick a tag first", true); return; } var n = 0;
    queue.forEach(function (t) { selected[t.index] = t.tags.indexOf(tag) >= 0;
      if (selected[t.index]) n++; }); toast(n + " row(s) tagged " + tag + " selected");
    renderCurrent(); }
  /* Type-to-assign + Esc-revert snapshots + fuzzy datalist. */
  var snapshots = {};
  var allAccounts = Array.prototype.map.call(
    document.querySelectorAll("#assign-account-list option"),
    function (o) { return o.value; });
  function fuzzyHit(q, s) { q = q.toLowerCase(); s = s.toLowerCase();
    if (s.indexOf(q) >= 0) return true; var i = 0;
    for (var j = 0; j < s.length && i < q.length; j++)
      if (s[j] === q[i]) i++;
    return i === q.length; }
  function filterAccounts() {
    var list = $("assign-account-list"); if (!list) return;
    var q = $("assign-account").value.trim();
    var hits = allAccounts.filter(function (a) {
      return !q || fuzzyHit(q, a); }).slice(0, 50);
    list.replaceChildren.apply(list, hits.map(function (a) {
      var o = document.createElement("option"); o.value = a;
      return o; })); }
  function restoreAccounts() {
    var list = $("assign-account-list"); if (!list) return;
    list.replaceChildren.apply(list, allAccounts.map(
      function (a) { var o = document.createElement("option");
        o.value = a; return o; })); }
  function snapshot(field) {
    if (field && !(field.id in snapshots))
      snapshots[field.id] = field.value; }
  function revertField(field) {
    if (!field) return;
    if (field.id in snapshots) field.value = snapshots[field.id];
    delete snapshots[field.id]; restoreAccounts(); field.blur();
    var row = rows()[cursor]; if (row) row.focus(); }
  function startTyping(ch) {
    if (!guard() || !current()) return;
    var field = $("assign-account");
    snapshots[field.id] = field.value;  /* Esc restores this */
    field.value = "expenses:" + ch;  /* family is expenses: */
    field.focus();
    field.setSelectionRange(field.value.length,
                            field.value.length);
    filterAccounts();
    field.dispatchEvent(new Event("input", {bubbles: true})); }
  function openAssignNote(item) {
    if (!item || !window.hlNote) return;
    hlNote.open(item.index, item.note || "", function (value) {
      item.note = value; renderCurrent();
      var btn = document.querySelector(
        '[data-assign-note="' + item.index + '"]');
      if (btn) { btn.classList.toggle("has-note", !!value);
        btn.setAttribute("data-tip",
          value || "Add note (Shift+N)"); } }); }
  /* Agent proposal hand-off: prefill only, never apply. */ try {
    var pending = sessionStorage.getItem("aledger-assign-proposal"); if (pending) {
      sessionStorage.removeItem("aledger-assign-proposal"); var proposal = JSON.parse(pending);
      if (proposal.account && $("assign-account")) { $("assign-account").value = proposal.account;
        toast("Agent proposal loaded — review, then Accept"); } } } catch (e) {}
  renderQuickChips(); renderCurrent(); document.addEventListener("click", function (ev) {
    var t = ev.target, hit = function (sel) { return t.closest && t.closest(sel); };
    if (hit("#assign-accept")) accept();
    else if (hit("#assign-skip")) skip();
    else if (hit("#assign-undo")) undo(); else if (hit("#assign-ai")) aiSuggest();
    else if (hit("#assign-note")) openAssignNote(current());
    else if (hit("[data-assign-note]")) {
      var ni = Number(hit("[data-assign-note]").dataset.assignNote);
      openAssignNote(queue.filter(function (x) {
        return Number(x.index) === ni; })[0]); }
    else if (hit("#assign-tag-apply")) applyTag($("assign-tag-input").value);
    else if (hit("#assign-select-all")) {
      var on = hit("#assign-select-all").checked;
      queue.forEach(function (t) { selected[t.index] = on; });
      renderCurrent();
    } else if (hit("#assign-select-tagged")) selectTagged();
 else if (hit("[data-quick-tag]")) {
      $("assign-tag-input").value = hit("[data-quick-tag]").dataset.quickTag;
      applyTag($("assign-tag-input").value); } else if (hit("[data-assign-tag]")) {
      var tag = hit("[data-assign-tag]").dataset.assignTag;
      $("assign-tag-input").value = tag; selectTagged(tag); } else if (hit(".assign-row")) {
      var row = hit(".assign-row"), at = rows().indexOf(row);
      if (t.classList.contains("assign-select")) {
        selected[row.dataset.index] = t.checked; renderCurrent();
      } else if (at >= 0) { cursor = at; renderCurrent(); } } });
  ["assign-account", "assign-tag-input"].forEach(function (id) {
    var f = $(id); if (!f) return;
    f.addEventListener("focus", function () { snapshot(f); });
    f.addEventListener("blur", function () {
      setTimeout(function () { delete snapshots[id];
        if (id === "assign-account") restoreAccounts(); }, 150); });
    f.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") { ev.preventDefault();
        ev.stopPropagation(); revertField(f); } }); });
  if ($("assign-account")) {
  $("assign-account").addEventListener("input", filterAccounts);
  $("assign-account").addEventListener("keydown", function (ev) {
    if (ev.key === "Enter") { ev.preventDefault(); accept(); }
    else if (ev.altKey && (ev.key === "i" || ev.key === "I")) { ev.preventDefault(); aiSuggest(); }
  });
  $("assign-tag-input").addEventListener("keydown", function (ev) {
    if (ev.key === "Enter") { ev.preventDefault(); applyTag(ev.target.value); } });
  }
  document.addEventListener("keydown", function (ev) {
    var tag = (ev.target.tagName || "").toLowerCase();
    var typing = tag === "input" || tag === "textarea" ||
      tag === "select" || ev.target.isContentEditable;
    if (window.hlKeys && window.hlKeys.isClearFilters(ev) && !typing) {
      /* Alt+Shift+A: keep org + date range */ ev.preventDefault();
      var keep = new URLSearchParams(), cur = new URLSearchParams(location.search);
      ["organization", "period", "offset", "begin", "end", "month", "range"]
        .forEach(function (k) { if (cur.get(k)) keep.set(k, cur.get(k)); });
      location.href = "/assign?" + keep.toString(); return; }
    /* Vim/list motions never fire while typing in a text
       field (autocomplete arrows keep menu behaviour; Esc
       in a field reverts + returns to the list), nor over
       an open dialog. */
    if (typing || ev.metaKey || ev.altKey) return;
    if (document.querySelector("dialog[open]")) return;
    /* Alt+T date range + Shift+E Editing: global handlers. */
    if (ev.shiftKey && (ev.key === "E" || ev.code === "KeyE")) return; var k = ev.key;
    var nav = window.hlKeys ? hlKeys.listNav(ev) : null;
    if (nav) { ev.preventDefault();
      if (nav.kind === "g") {
        if (gPending) { clearTimeout(gPending); gPending = 0;
          moveTo(0); }
        else gPending = setTimeout(function () {
          gPending = 0; startTyping("g"); }, 600);
      } else if (nav.kind === "top") moveTo(0);
      else if (nav.kind === "bottom") moveTo(queue.length - 1);
      else if (nav.kind === "page")
        move(nav.dir * pageSize(nav.half));
      else move(nav.delta);
      return; }
    if (ev.ctrlKey) return; /* Ctrl+Z etc: global handlers */
    else if (k === " ") { ev.preventDefault(); if (current()) { selected[current().index] =
        !selected[current().index]; renderCurrent(); } } else if (k === "v" || k === "V") {
      visual = visual >= 0 ? -1 : cursor;
      if (visual >= 0 && current()) selected[current().index] = true;
      toast(visual >= 0 ? "Visual select: motions extend" : "Visual select off"); renderCurrent();
    } else if (k === "Escape") { visual = -1; renderCurrent(); }
    else if (k === "E" || k === "e") { ev.preventDefault();
      $("assign-account").focus(); $("assign-account").select(); }
    else if (k === "T") { ev.preventDefault(); $("assign-tag-input").focus(); }
    else if (k === "I" && ev.shiftKey) { ev.preventDefault(); aiSuggest(); }
    else if (k === "N" && ev.shiftKey) { ev.preventDefault();
      openAssignNote(current()); }
    else if (k === "s") skip(); else if (k === "u") undo();
    else if (k === "B") { ev.preventDefault();
      $("assign-account").focus(); $("assign-account").select(); }
    else if (k === "Enter" && current()) accept();
    /* Type-to-assign: any other printable character starts
       typing an account. Command keys above keep their jobs
       (j/k/gg/G/v/s/u/e/E/T/B, Shift+I/N, Space, Enter,
       Esc, arrows/PgUp/PgDn/Home/End, Ctrl+D/U/F/B);
       plain i/n/t/b… type into the field. */
    else if (k.length === 1 && k !== "/" && k !== "?") {
      ev.preventDefault(); startTyping(k); } }); })();
