/* ALedger bulk edit — selected transactions, any field except
   amount/description (server rejects those). One POST to
   /api/transactions/bulk-edit (services.bulk_edit, one undo),
   then the view refreshes IN PLACE via hlRefreshView (the live
   -search content swap): Editing mode, selection, highlight,
   scroll, filters, Accounts totals, title total and chart all
   update; changed rows flash; rows that left the filter are
   counted in the toast. B focuses the panel, Enter applies,
   Esc returns to the rows. */
(function () {
  "use strict";
  function $(id) { return document.getElementById(id); }
  var LABELS = {date: "date", from_account: "From account",
    to_account: "To account", status: "status", tags: "tags",
    comment: "comment"};
  function selectedIndexes() {
    return Array.prototype.slice.call(
      document.querySelectorAll(".txn-select:checked"))
      .map(function (b) { return parseInt(b.value, 10); })
      .filter(function (n) { return !isNaN(n); });
  }
  function collectFields() {
    var fields = {};
    var date = $("bulk-date").value.trim();
    if (date) fields.date = date;
    var from = $("bulk-from-account").value.trim();
    if (from) fields.from_account = from;
    var to = $("bulk-account").value.trim();
    if (to) fields.to_account = to;
    var status = $("bulk-status").value;
    if (status) fields.status = status;
    var tagsMode = $("bulk-tags-mode").value;
    if (tagsMode) fields.tags = {mode: tagsMode,
      values: $("bulk-tags").value.split(",")
        .map(function (t) { return t.trim(); })
        .filter(Boolean)};
    var commentMode = $("bulk-comment-mode").value;
    if (commentMode) fields.comment = {mode: commentMode,
      value: $("bulk-comment").value.trim()};
    return fields;
  }
  function flashChanged(changed) {
    var present = 0;
    changed.forEach(function (index) {
      var box = document.querySelector(
        '.txn-select[value="' + index + '"]');
      var row = box && box.closest("tr");
      if (!row) return;
      present++;
      row.classList.remove("bulk-updated");
      void row.offsetWidth; /* restart the flash */
      row.classList.add("bulk-updated");
      setTimeout(function () {
        row.classList.remove("bulk-updated"); }, 2400);
    });
    return present;
  }
  function apply() {
    var A = window.hlApp;
    if (!A || !A.canWrite) {
      window.hlToast("Read-only: viewer role", true); return; }
    if (!A.editMode()) {
      window.hlToast("Turn on Editing mode first (Shift+E)",
        true); return; }
    var indexes = selectedIndexes();
    if (!indexes.length) {
      window.hlToast("Select transactions first (Space / v)",
        true); return; }
    var fields = collectFields();
    if (!Object.keys(fields).length) {
      window.hlToast("Set at least one field to change", true);
      return; }
    var btn = $("bulk-apply");
    btn.disabled = true;
    A.api("POST", "/api/transactions/bulk-edit",
      {organization: A.org, indexes: indexes, fields: fields})
      .then(function (data) {
        var changed = data.changed_indexes || [];
        var names = (data.fields_changed || []).map(
          function (f) { return LABELS[f] || f; }).join(", ");
        var msg = "Updated " + changed.length +
          " transaction(s): " + names;
        if (data.resolved_date)
          msg += " (date → " + data.resolved_date + ")";
        var splits = (data.skipped || []).length;
        if (splits) msg += "; " + splits +
          " split(s): From/To skipped";
        if ((data.unchanged_indexes || []).length)
          msg += "; " + data.unchanged_indexes.length +
            " already matched";
        var refresh = window.hlRefreshView ?
          window.hlRefreshView() : Promise.reject(new Error());
        return refresh.then(function () {
          var present = flashChanged(changed);
          var gone = changed.length - present;
          if (gone > 0) msg += "; " + gone +
            " no longer match the current filter";
          window.hlToast(msg);
        }).catch(function () {
          window.hlToast(msg); location.reload(); });
      })
      .catch(function (e) { window.hlToast(e.message, true); })
      .then(function () {
        btn.disabled = !(window.hlApp && window.hlApp.editMode());
      });
  }
  function clearFields() {
    ["bulk-date", "bulk-from-account", "bulk-account",
     "bulk-tags", "bulk-comment"].forEach(function (id) {
      if ($(id)) $(id).value = ""; });
    ["bulk-status", "bulk-tags-mode", "bulk-comment-mode"]
      .forEach(function (id) { if ($(id)) $(id).value = ""; });
    if ($("bulk-ai-proposal"))
      $("bulk-ai-proposal").replaceChildren();
  }
  function aiSuggest() {
    var A = window.hlApp, proposal = $("bulk-ai-proposal");
    var descs = Array.prototype.slice.call(
      document.querySelectorAll(".txn-select:checked"))
      .map(function (b) {
        var row = b.closest("tr");
        var cell = row && row.querySelector(
          ".txn-desc, td:nth-child(3)");
        return cell ? cell.textContent.trim() : ""; })
      .filter(Boolean);
    if (!descs.length) {
      window.hlToast("Select transactions first (Space / v)",
        true); return; }
    var candidates = Array.prototype.slice.call(
      document.querySelectorAll("#entry-account-list option"))
      .map(function (o) { return o.value; });
    proposal.textContent = "Asking AI…";
    A.api("POST", "/api/ai/suggest", {organization: A.org,
      descriptions: descs, candidates: candidates,
      allow_new: true}).then(function (data) {
      var first = data.suggestions && data.suggestions[0];
      var obj = (data.suggestion &&
        typeof data.suggestion === "object") ?
        data.suggestion : first;
      var s = (typeof data.suggestion === "string" &&
        data.suggestion) ||
        (obj && (obj.suggestion || obj.category || obj.account));
      proposal.replaceChildren();
      if (!s || typeof s !== "string") {
        proposal.textContent = "No AI suggestion."; return; }
      var label = document.createElement("b");
      label.textContent = "AI proposes " + s +
        (obj && obj.is_new ? " (new)" : "");
      var use = document.createElement("button");
      use.type = "button"; use.textContent = "Use";
      use.addEventListener("click", function () {
        $("bulk-account").value = s;
        proposal.replaceChildren(); $("bulk-account").focus(); });
      var no = document.createElement("button");
      no.type = "button"; no.textContent = "Dismiss";
      no.addEventListener("click", function () {
        proposal.replaceChildren(); });
      proposal.append(label, use, no);
    }).catch(function (e) { proposal.replaceChildren();
      window.hlToast("AI unavailable: " + e.message +
        (e.hint ? " (" + e.hint + ")" : ""), true); });
  }
  function aiAutoAssign() {
    var A = window.hlApp;
    if (!A || !A.canWrite) {
      window.hlToast("Read-only: viewer role", true); return; }
    if (!A.editMode()) {
      window.hlToast("Turn on Editing mode first (Shift+E)",
        true); return; }
    var indexes = selectedIndexes();
    if (!indexes.length) {
      window.hlToast("Select transactions first (Space / v)",
        true); return; }
    var btn = $("bulk-ai-assign");
    btn.disabled = true;
    window.hlToast("Asking AI for " + indexes.length +
      " transaction(s)…");
    A.api("POST", "/api/ai/auto-assign",
      {organization: A.org, indexes: indexes})
      .then(function (d) {
        if (window.hlHistory) hlHistory.setHistory(d.history);
        var assigned = d.assigned || [], props = d.proposals || [];
        var news = assigned.filter(function (a) {
          return a.is_new; }).length;
        var msg = "AI auto-assigned " + assigned.length +
          " of " + indexes.length +
          (props.length ? "; " + props.length +
            " below confidence threshold (not applied)" : "") +
          (news ? "; " + news + " new account(s)" : "") +
          ((d.skipped || []).length ? "; " +
            d.skipped.length + " skipped" : "");
        var refresh = window.hlRefreshView ?
          window.hlRefreshView() : Promise.reject(new Error());
        return refresh.then(function () {
          flashChanged(d.changed_indexes || []);
          window.hlToast(msg, false, assigned.length ? {
            actionLabel: "Undo",
            onAction: function () {
              if (window.hlHistory) hlHistory.undo(); }} : null);
        }).catch(function () {
          window.hlToast(msg); location.reload(); });
      }).catch(function (e) {
        window.hlToast("AI unavailable: " + e.message +
          (e.hint ? " (" + e.hint + ")" : ""), true); })
      .then(function () {
        btn.disabled = !(window.hlApp && window.hlApp.editMode());
      });
  }
  function focusPanel() {
    var panel = $("bulk-edit-panel");
    if (!panel) return;
    var tab = document.querySelector(
      '[data-detail-tab="details"]');
    if (tab) tab.click();
    if (window.innerWidth <= 1100) {
      var detail = $("detail");
      if (detail) detail.classList.add("mobile-open"); }
    panel.scrollIntoView({block: "nearest"});
    var first = $("bulk-date");
    if (first) first.focus();
  }
  document.addEventListener("click", function (ev) {
    if (!ev.target.closest) return;
    if (ev.target.closest("#bulk-apply")) apply();
    else if (ev.target.closest("#bulk-clear")) clearFields();
    else if (ev.target.closest("#bulk-ai-assign")) aiAutoAssign();
    else if (ev.target.closest("#bulk-ai")) aiSuggest();
  });
  document.addEventListener("keydown", function (ev) {
    var panel = $("bulk-edit-panel");
    var inPanel = panel && ev.target.closest &&
      ev.target.closest("#bulk-edit-panel");
    if (inPanel && ev.key === "Enter" &&
        ev.target.tagName !== "BUTTON") {
      ev.preventDefault(); apply(); return; }
    if (inPanel && ev.key === "Escape") {
      ev.preventDefault();
      var row = document.querySelector(
        "#txn-table tbody tr.cursor");
      if (row) row.focus();
      else if (document.activeElement)
        document.activeElement.blur();
      return; }
    /* B (Shift+b): focus Bulk Edit. Never while typing. */
    if (ev.key === "B" && !ev.ctrlKey && !ev.altKey &&
        !ev.metaKey && window.hlKeys &&
        !window.hlKeys.isTyping(ev.target) &&
        !window.hlKeys.isInteractive(ev.target)) {
      var help = $("help-overlay"), entry = $("entry-panel");
      if ((help && help.classList.contains("open")) ||
          (entry && entry.classList.contains("open"))) return;
      ev.preventDefault(); focusPanel(); }
  });
  window.hlBulkEdit = {apply: apply, aiAutoAssign: aiAutoAssign, collectFields: collectFields,
    flashChanged: flashChanged, focusPanel: focusPanel};
})();
