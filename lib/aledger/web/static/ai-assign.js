/* Shared Ask AI auto-assign runner (Assign top bar, tray,
   Bulk Edit): multi-select entries are determined
   INDIVIDUALLY server-side (one model call/cache hit and one
   threshold decision per entry, services.ai_assign), collected,
   then committed once — one Undo for the batch. The run is a
   cancellable job: progress n/m lives in one status-bar
   message with a Cancel action; cancelling before the single
   commit writes nothing. Below-threshold entries come back
   as per-entry proposals; splits are skipped; one entry's
   error never discards the others. */
(function () {
  "use strict";
  var A = window.hlApp || {};
  function toast(msg, err, opts) {
    if (window.hlStatus) return window.hlStatus(msg, err, opts);
    if (A.toast) return A.toast(msg, err, opts);
  }
  function pct(c) { return Math.round((c || 0) * 100) + "%"; }

  /* One-line batch summary from the server summary counts. */
  function summaryText(d, total) {
    var s = d.summary || {};
    var assigned = (d.assigned || []).length;
    if (d.cancelled)
      return "AI auto-assign cancelled — nothing written";
    var msg = "AI assigned " + assigned + " of " +
      (s.requested || total) + " individually";
    if (s.below_threshold) msg += "; " + s.below_threshold +
      " below threshold (proposal only)";
    var otherProps = (s.proposals || 0) -
      (s.below_threshold || 0);
    if (otherProps > 0) msg += "; " + otherProps +
      " proposal(s) not applied";
    if (s.new_accounts) msg += "; " + s.new_accounts +
      " new account(s)";
    if (s.skipped) msg += "; " + s.skipped +
      " skipped (split/missing)";
    if (s.errors) msg += "; " + s.errors + " error(s)";
    return msg;
  }

  /* Per-entry proposal chips into `box`: description (from
     the caller's map, textContent only) -> account · conf ·
     reason. Clicking a chip calls onPick(proposal). */
  function renderProposals(box, proposals, descriptions,
                           onPick) {
    if (!box) return;
    box.replaceChildren();
    (proposals || []).forEach(function (p) {
      var chip = document.createElement("button");
      chip.type = "button";
      chip.className = "ai-proposal-chip";
      var desc = descriptions && descriptions[p.index];
      chip.textContent = (desc ? desc + " → " : "") +
        p.account + " · " + pct(p.confidence) +
        (p.is_new ? " · new" : "") +
        (p.reason ? " — " + p.reason : "");
      chip.title = "AI proposal for this entry only" +
        (onPick ? " — click to load it for review" : "");
      if (onPick) chip.addEventListener("click", function () {
        onPick(p); });
      else chip.disabled = true;
      box.appendChild(chip);
    });
  }

  /* run(indexes, {onProgress, onDone}) -> Promise<result>.
     onDone(result) also fires for cancelled; errors reject
     with e.message/e.hint. Progress + Cancel ride one keyed
     status-bar message; onProgress(done,total) lets the
     surface mirror n/m in its own bar/button. */
  function run(indexes, opts) {
    opts = opts || {};
    var total = indexes.length;
    var jobId = null, cancelling = false;
    function progress(done) {
      var msg = (cancelling ? "Cancelling AI… " :
        "Asking AI individually… ") + done + "/" + total;
      toast(msg, false, {key: "ai-assign", timeout: 120000,
        actionLabel: cancelling ? null : "Cancel",
        keepOnAction: true,
        onAction: cancelling ? null : cancel});
      if (opts.onProgress) opts.onProgress(done, total);
    }
    function cancel() {
      if (!jobId || cancelling) return;
      cancelling = true;
      progress(0);
      A.api("POST", "/api/ai/auto-assign/jobs/" + jobId +
        "/cancel", {organization: A.org}).catch(function () {});
    }
    function finish(d) {
      if (window.hlHistory && d.history)
        hlHistory.setHistory(d.history);
      var result = d.result || d;
      var assigned = (result.assigned || []).length;
      toast(summaryText(result, total),
        !assigned && !result.cancelled,
        {key: "ai-assign",
         actionLabel: assigned ? "Undo" : null,
         onAction: assigned ? function () {
           if (window.hlHistory) hlHistory.undo(); } : null});
      if (opts.onDone) opts.onDone(result);
      return result;
    }
    progress(0);
    var doneActivity = window.hlAiActivity ?
      hlAiActivity.register("Ask AI auto-assign", cancel) :
      function () {};
    return A.api("POST", "/api/ai/auto-assign",
      {organization: A.org, indexes: indexes, async: true})
      .then(function (d) {
        jobId = d.job_id;
        return new Promise(function (resolve, reject) {
          (function poll() {
            A.api("GET", "/api/ai/auto-assign/jobs/" + jobId +
              "?organization=" +
              encodeURIComponent(A.org || ""))
              .then(function (v) {
                if (window.hlAiActivity) hlAiActivity.notify(v);
                if (v.status === "running" ||
                    v.status === "cancelling") {
                  progress(v.completed || 0);
                  setTimeout(poll, 300);
                } else if (v.status === "error") {
                  var e = new Error(
                    (v.error && v.error.message) ||
                    "AI auto-assign failed");
                  e.code = v.error && v.error.code;
                  e.hint = v.error && v.error.hint;
                  reject(e);
                } else resolve(finish(v));
              }).catch(reject);
          })();
        });
      })
      .then(function (r) { doneActivity(); return r; })
      .catch(function (e) {
        doneActivity();
        if (e.code === "ai-cancelled") throw e;
        toast("AI unavailable: " + e.message +
          (e.hint ? " (" + e.hint + ")" : ""), true,
          {key: "ai-assign"});
        throw e;
      });
  }

  window.hlAiAssign = {run: run, summaryText: summaryText,
                       renderProposals: renderProposals,
                       pct: pct};
})();
