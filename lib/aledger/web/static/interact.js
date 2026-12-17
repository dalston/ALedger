/* ALedger parity interactions — transactions/calendar/agent/
   workflows/keyboard. Shared helpers from app.js (window.hlApp). */
(function () {
  "use strict";
  var A = window.hlApp;
  var api = A.api, mutate = A.mutate, toast = A.toast, org = A.org;
  function $(id) { return document.getElementById(id); }
  /* Transaction selection + detail + actions */
  function showDetail(row) {
    var body = $("panel-txn-details-body");
    if (!body) return;
    body.replaceChildren();
    var dl = document.createElement("dl");
    dl.className = "kv";
    [["Date", row.getAttribute("data-date")],
     ["Description", row.getAttribute("data-description")],
     ["Account", row.getAttribute("data-account")],
     ["Amount", row.getAttribute("data-amount")],
     ["Journal index", row.getAttribute("data-index")]
    ].forEach(function (pair) {
      var dt = document.createElement("dt");
      dt.textContent = pair[0];
      var dd = document.createElement("dd");
      dd.textContent = pair[1] || "";
      dl.appendChild(dt); dl.appendChild(dd);
    });
    body.appendChild(dl);
  }
  var rows = Array.prototype.slice.call(
    document.querySelectorAll("#txn-table tbody tr"));
  var cursor = -1;
  function setCursor(i) {
    if (!rows.length) return;
    cursor = Math.max(0, Math.min(rows.length - 1, i));
    rows.forEach(function (r, j) {
      r.classList.toggle("cursor", j === cursor);
    });
    rows[cursor].scrollIntoView({block: "nearest"});
    showDetail(rows[cursor]);
  }
  /* Multi-selection (Space/Ctrl/Shift-click/checkbox): shared
     wiring in selection.js, one checkbox-backed set. */
  if (window.hlSelection) window.hlSelection.wireTransactions(
    rows, {table: $("txn-table"), count: $("bulk-count"),
      setCursor: setCursor,
      getCursor: function () { return cursor; }});
  document.querySelectorAll(".txn-actions").forEach(function (span) {
    span.addEventListener("click", function (ev) {
      var action = ev.target.getAttribute("data-action");
      if (!action) return;
      if (!A.editMode()) { toast("Turn on Edit mode first", true); return; }
      var index = span.getAttribute("data-index");
      if (action === "delete") {
        if (!confirm("Delete this transaction?")) return;
        mutate("DELETE", "/api/entry/" + index,
          {organization: org});
        return;
      }
      if (action === "tag") {
        var tag = prompt("Tag to add (prefix - to remove):");
        if (!tag) return;
        var remove = tag.charAt(0) === "-";
        mutate("POST", "/api/entry/" + index + "/tags",
          {organization: org, tag: remove ? tag.slice(1) : tag,
           action: remove ? "remove" : "add"});
        return;
      }
      var desc = prompt("Description:",
        span.getAttribute("data-description"));
      if (desc === null) return;
      var acct = prompt("Account:",
        span.getAttribute("data-account"));
      if (acct === null) return;
      var day = prompt("Date (YYYY-MM-DD):",
        span.getAttribute("data-date"));
      if (day === null) return;
      mutate("PATCH", "/api/entry/" + index,
        {organization: org, description: desc, account: acct,
         date: day});
    });
  });
  var bulkBtn = $("bulk-apply");
  if (bulkBtn) bulkBtn.addEventListener("click", function () {
    var account = $("bulk-account").value.trim();
    var picked = Array.prototype.slice.call(
      document.querySelectorAll(".txn-select:checked"));
    if (!account || !picked.length) {
      toast("Select transactions and an account", true); return;
    }
    if (!confirm("Reassign accounts for " + picked.length +
        " transaction(s) to " + account + "?")) return;
    var chain = Promise.resolve();
    picked.forEach(function (box) {
      chain = chain.then(function () {
        return api("PATCH", "/api/entry/" + box.value,
          {organization: org, account: account});
      });
    });
    chain.then(function () { toast("Saved."); location.reload(); })
      .catch(function (e) { toast(e.message, true); });
  });

  var renameForm = $("rename-account-form");
  if (renameForm) renameForm.addEventListener("submit",
    function (ev) {
      ev.preventDefault();
      if (!confirm("Rename account everywhere?")) return;
      mutate("POST", "/api/accounts/rename",
        {organization: org, old: renameForm.old.value.trim(),
         new: renameForm.new.value.trim()});
    });
  var undoBtn = $("undo-btn");
  if (undoBtn) undoBtn.addEventListener("click", function () {
    mutate("POST", "/api/entry/undo", {organization: org});
  });

  /* Recategorize preview/confirm (Transactions view) */
  var recatPreview = $("recategorize-preview");
  var recatConfirm = $("recategorize-confirm");
  if (recatPreview) recatPreview.addEventListener("click", function () {
    api("POST", "/api/recategorize", {organization: org,
      dry_run: true,
      all: $("recategorize-all").checked}).then(function (data) {
      var box = $("recategorize-result");
      box.replaceChildren();
      var head = document.createElement("p");
      head.textContent = "Dry run: " + data.changed + " of " +
        data.scanned + " transaction(s) would change.";
      box.appendChild(head);
      var list = document.createElement("ul");
      data.changes.forEach(function (c) {
        var li = document.createElement("li");
        li.textContent = c.date + "  " + c.old_account + " -> " +
          c.new_account + " (" + c.source + ")";
        list.appendChild(li);
      });
      box.appendChild(list);
      recatConfirm.disabled = !data.changed;
    }).catch(function (e) { toast(e.message, true); });
  });
  if (recatConfirm) recatConfirm.addEventListener("click", function () {
    mutate("POST", "/api/recategorize", {organization: org,
      dry_run: false, confirm: true,
      all: $("recategorize-all").checked});
  });

  /* Calendar nav + day detail (server-rendered grid) */
  var grid = $("calendar-grid");
  function calMonthShift(delta) {
    if (!grid) return;
    var month = grid.getAttribute("data-month");
    var y = parseInt(month.slice(0, 4), 10);
    var m = parseInt(month.slice(5, 7), 10) + delta;
    while (m < 1) { m += 12; y -= 1; }
    while (m > 12) { m -= 12; y += 1; }
    var q = new URLSearchParams(location.search);
    q.set("month", y + "-" + (m < 10 ? "0" : "") + m);
    location.href = location.pathname + "?" + q.toString();
  }
  if ($("calendar-prev")) $("calendar-prev").addEventListener(
    "click", function () { calMonthShift(-1); });
  if ($("calendar-next")) $("calendar-next").addEventListener(
    "click", function () { calMonthShift(1); });
  if ($("calendar-today")) $("calendar-today").addEventListener(
    "click", function () {
      var q = new URLSearchParams(location.search);
      q.delete("month");
      location.href = location.pathname + "?" + q.toString();
    });
  document.querySelectorAll(".cal-day[data-date]").forEach(
    function (cell) {
      cell.addEventListener("click", function () {
        document.querySelectorAll(".cal-day").forEach(function (c) {
          c.classList.toggle("selected", c === cell);
        });
        var q = new URLSearchParams(location.search);
        q.set("search", "");
        q.set("period", "day");
        q.set("begin", cell.getAttribute("data-date"));
        q.set("end", cell.getAttribute("data-date"));
        var box = $("calendar-day");
        box.replaceChildren();
        var link = document.createElement("a");
        link.href = "/transactions?" + q.toString();
        link.textContent = "View " +
          cell.getAttribute("data-date") + " in Transactions →";
        box.appendChild(link);
      });
    });

  /* Agent + workflows */
  var agentBtn = $("agent-submit");
  if (agentBtn) agentBtn.addEventListener("click", function () {
    var question = $("agent-input").value.trim();
    if (!question) return;
    var box = $("agent-messages");
    var mine = document.createElement("p");
    mine.textContent = "You: " + question;
    box.appendChild(mine);
    api("POST", "/api/agent",
      {organization: org, question: question})
      .then(function (data) {
        var reply = document.createElement("p");
        reply.textContent = data.answer || "(no answer)";
        box.appendChild(reply);
      }).catch(function (e) { toast(e.message, true); });
  });
  document.querySelectorAll(".wf-run").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (!confirm("Run workflow " +
          btn.getAttribute("data-name") + "?")) return;
      mutate("POST", "/api/workflows/run",
        {organization: org, name: btn.getAttribute("data-name")},
        function (data) {
          $("wf-run-output").textContent =
            "Workflow finished: " + (data.status || "ok");
        });
    });
  });
  document.querySelectorAll("[data-widget-expand]").forEach(
    function (btn) {
      btn.addEventListener("click", function () {
        btn.closest(".widget").classList.toggle("wide");
      });
    });

  /* Keyboard — original bindings */
  var VIEWS = ["/", "/budget", "/burndown", "/transactions",
    "/calendar", "/workflows", "/rules", "/import", "/journal"];
  document.addEventListener("keydown", function (ev) {
    var tag = (ev.target.tagName || "").toLowerCase();
    var typing = tag === "input" || tag === "textarea" ||
      tag === "select" || ev.target.isContentEditable;
    if (ev.key === "Escape") {
      /* app.js closes the topmost layer (help/entry/drawer/nav)
         and returns focus to its toggle. */
      if (window.hlShell && window.hlShell.closeTop()) return;
      $("help-overlay").classList.remove("open");
      var panel = $("entry-panel");
      if (panel) panel.classList.remove("open");
      if (typing) ev.target.blur();
      return;
    }
    if (typing) return;
    if (ev.altKey || ev.ctrlKey || ev.metaKey) return;
    if (ev.shiftKey && ev.key === "ArrowLeft") A.shiftPeriod(-1);
    else if (ev.shiftKey && ev.key === "ArrowRight") A.shiftPeriod(1);
    else if (ev.shiftKey && ev.key === "ArrowUp") A.zoomPeriod(1);
    else if (ev.shiftKey && ev.key === "ArrowDown") A.zoomPeriod(-1);
    else if (ev.key === "j" || ev.key === "ArrowDown") {
      ev.preventDefault(); setCursor(cursor + 1);
    } else if (ev.key === "k" || ev.key === "ArrowUp") {
      ev.preventDefault(); setCursor(cursor - 1);
    } else if (ev.key === "g") setCursor(0);
    else if (ev.key === "G") setCursor(rows.length - 1);
    else if (ev.key === "/") {
      ev.preventDefault();
      var search = $("search-box");
      if (search) search.focus();
    } else if (ev.key === "?") {
      if (window.hlShell) {
        window.hlShell.toggleHelp(document.activeElement);
      } else {
        $("help-overlay").classList.toggle("open");
      }
    } else if (ev.key === "n") {
      /* Route through the button so entry.js focuses the form
         and Esc can return focus to it. */
      var entryBtn = $("entry-open");
      if (entryBtn) entryBtn.click();
      else {
        var entry = $("entry-panel");
        if (entry) entry.classList.add("open");
      }
    } else if (ev.key >= "1" && ev.key <= "9") {
      var q = new URLSearchParams(location.search);
      if (ev.key === "9" &&
          !document.querySelector('[data-view="journal"]'))
        return;
      location.href = VIEWS[Number(ev.key) - 1] + "?" + q.toString();
    } else if (ev.key === "h") calMonthShift(-1);
    else if (ev.key === "l") calMonthShift(1);
    else if (ev.key === "t" && grid) $("calendar-today").click();
  });
  /* #help-close is wired in app.js (focus return to opener). */
})();
