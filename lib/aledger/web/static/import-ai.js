/* Import AI suggestions: per-row Apply/Dismiss (never
   auto-applied) + included-rows run determining EACH row
   individually with progress/cancel. Split from import.js
   for the module size cap; deps injected by import.js. */
(function () { "use strict";
  window.hlImportAi = function (deps) {
    var state = deps.state, accounts = deps.accounts;
    var canWrite = deps.canWrite, org = deps.org;
    var el = deps.el, api = deps.api, fail = deps.fail;
    var pct = deps.pct, setAccount = deps.setAccount;
    var $ = deps.$;
  /* AI suggestion: Apply/Dismiss only, never auto-applied.
       Included-rows run determines EACH row individually. */
    function showAiSuggestion(row, td, suggestion, confidence) {
      td.querySelectorAll(".import-suggestion").forEach(
        function (b) { b.remove(); });
      var box = el("span", "import-suggestion",
        "AI suggests: " + suggestion +
        (confidence !== undefined ?
          " (" + pct(confidence) + "%)" : ""));
      var apply = el("button", ""); apply.type = "button";
      if (window.hlActionIcon) hlActionIcon(apply, "check",
        "Apply AI suggestion");
      apply.addEventListener("click", function () {
        setAccount(row, suggestion, "ai (applied)");
        box.remove(); });
      var dismiss = el("button", ""); dismiss.type = "button";
      if (window.hlActionIcon) hlActionIcon(dismiss, "x",
        "Dismiss AI suggestion");
      dismiss.addEventListener("click", function () {
        box.remove(); });
      box.appendChild(apply); box.appendChild(dismiss);
      td.appendChild(box); }
    function aiForRow(row) {
      return api("/api/ai/suggest", {organization: org,
        allow_new: true, description: row.description,
        candidates: accounts}).then(function (d) {
        var first = d.suggestions && d.suggestions[0];
        var found = d.suggestion || first || d;
        var suggestion = typeof found === "string" ? found :
          (found.suggestion || found.category || found.account);
        var confidence = d.confidence ||
          (found && found.confidence);
        if (!suggestion) throw new Error("AI had no suggestion.");
        if (row.aiTd) showAiSuggestion(row, row.aiTd,
          suggestion, confidence);
        return suggestion; }); }
    function aiCell(row) {
      var td = el("td"); td.setAttribute("data-label", "AI");
      var btn = el("button", "import-ai-btn");
      btn.type = "button"; btn.disabled = !canWrite || row.duplicate;
      if (window.hlActionIcon) hlActionIcon(btn, "ai",
        "AI Suggestion (I) — proposal only");
      row.aiBtn = btn; row.aiTd = td;
      btn.addEventListener("click", function () {
        btn.disabled = true; btn.setAttribute("aria-busy", "true");
        aiForRow(row).then(function () {
          btn.disabled = false; btn.removeAttribute("aria-busy");
        }).catch(function (e) {
          btn.disabled = false; btn.removeAttribute("aria-busy");
          fail("AI unavailable: " + e.message +
            (e.hint ? " (" + e.hint + ")" : "") +
            " — pick an account manually."); }); });
      td.appendChild(btn);
      return td; }
    function aiAllIncluded() {
      var btn = $("import-ai-all-btn");
      if (state.aiRunning) { state.aiCancel = true;
        if (btn) btn.textContent = "Cancelling AI…"; return; }
      if (!canWrite || !state.preview) return;
      var rows = state.preview.rows.filter(function (r) {
        return r.include && !r.duplicate; });
      if (!rows.length) { fail("No included rows for AI."); return; }
      state.aiRunning = true; state.aiCancel = false;
      var done = 0, failed = 0;
      function progress() { if (btn) btn.textContent =
        "✦ Asking AI individually " + done + "/" + rows.length +
        " — click to cancel"; }
      progress();
      var chain = Promise.resolve();
      rows.forEach(function (row) {
        chain = chain.then(function () {
          if (state.aiCancel) return;
          return aiForRow(row).catch(function () { failed++; })
            .then(function () { done++; progress(); }); }); });
      chain.then(function () {
        state.aiRunning = false;
        if (btn) btn.textContent =
          "✦ AI suggestions for included rows";
        if (window.hlToast) hlToast(state.aiCancel ?
          "AI suggestions cancelled at " + done + "/" +
            rows.length + " — proposals shown stay per row" :
          "AI suggestions ready for " + (done - failed) +
            " of " + rows.length + " included rows" +
            (failed ? "; " + failed + " failed" : ""),
          !!failed && !state.aiCancel); }); }
    return {aiCell: aiCell, aiAllIncluded: aiAllIncluded};
  };
})();
