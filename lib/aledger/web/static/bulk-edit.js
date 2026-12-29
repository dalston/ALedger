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
    /* Proposal-only, but INDIVIDUAL: one determination per
       selected entry (per_item), listed per entry — never
       one common account forced on the selection. Clicking
       a chip loads that account into the To field only. */
    var A = window.hlApp, proposal = $("bulk-ai-proposal");
    var rows = Array.prototype.slice.call(
      document.querySelectorAll(".txn-select:checked"))
      .map(function (b) {
        var row = b.closest("tr");
        var cell = row && row.querySelector(
          ".txn-desc, td:nth-child(3)");
        return {index: parseInt(b.value, 10),
                description: cell ?
                  cell.textContent.trim() : ""}; })
      .filter(function (r) { return r.description; });
    if (!rows.length) {
      window.hlToast("Select transactions first (Space / v)",
        true); return; }
    var candidates = Array.prototype.slice.call(
      document.querySelectorAll("#entry-account-list option"))
      .map(function (o) { return o.value; });
    proposal.textContent = "Asking AI individually for " +
      rows.length + " transaction(s)…";
    A.api("POST", "/api/ai/suggest", {organization: A.org,
      descriptions: rows.map(function (r) {
        return r.description; }),
      candidates: candidates, allow_new: true,
      per_item: true}).then(function (data) {
      proposal.replaceChildren();
      var descs = {};
      rows.forEach(function (r) {
        descs[r.index] = r.description; });
      var props = (data.suggestions || []).map(
        function (sug, i) {
          return {index: rows[i].index,
                  account: sug.suggestion,
                  confidence: sug.confidence,
                  is_new: sug.is_new,
                  reason: sug.error ||
                    (sug.rationale || "")}; })
        .filter(function (p) { return p.account; });
      if (window.hlAiAssign) hlAiAssign.renderProposals(
        proposal, props, descs, function (p) {
          $("bulk-account").value = p.account;
          $("bulk-account").focus(); });
      var failed = rows.length - props.length;
      if (!props.length)
        proposal.textContent = "No AI suggestions.";
      else if (failed) {
        var note = document.createElement("span");
        note.textContent = failed + " entr" +
          (failed === 1 ? "y" : "ies") + " had no suggestion";
        proposal.appendChild(note); }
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
    var descs = {};
    document.querySelectorAll(".txn-select:checked")
      .forEach(function (b) {
        var cell = b.closest("tr") &&
          b.closest("tr").querySelector(
            ".txn-desc, td:nth-child(3)");
        descs[b.value] = cell ? cell.textContent.trim() : "";
      });
    var run = window.hlAiAssign ? hlAiAssign.run(indexes, {
      onProgress: function (done, total) {
        btn.textContent = "✦ AI Auto-Assign " + done +
          "/" + total; }})
      : Promise.reject(new Error("AI runner unavailable"));
    run.then(function (d) {
      if (window.hlAiAssign) hlAiAssign.renderProposals(
        $("bulk-ai-proposal"), d.proposals || [], descs,
        function (p) {
          $("bulk-account").value = p.account;
          $("bulk-account").focus(); });
      var refresh = window.hlRefreshView ?
        window.hlRefreshView() : Promise.reject(new Error());
      return refresh.then(function () {
        flashChanged(d.changed_indexes || []);
      }).catch(function () { location.reload(); });
    }).catch(function () {})
      .then(function () {
        btn.textContent = "✦ AI Auto-Assign selected";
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
