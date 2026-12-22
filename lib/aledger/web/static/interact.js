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
  /* Live rows: dynamic search swaps #content (both modes),
     so never cache row elements across a swap. */
  function rows() {
    return Array.prototype.slice.call(
      document.querySelectorAll("#txn-table tbody tr"));
  }
  var cursor = -1;
  var CURSOR_KEY = "aledger-txn-cursor:" + org;
  function setCursor(i) {
    var list = rows();
    if (!list.length) return;
    cursor = Math.max(0, Math.min(list.length - 1, i));
    list.forEach(function (r, j) {
      r.classList.toggle("cursor", j === cursor);
    });
    try {
      sessionStorage.setItem(CURSOR_KEY,
        list[cursor].getAttribute("data-index") || "");
    } catch (e) {}
    list[cursor].scrollIntoView({block: "nearest"});
    showDetail(list[cursor]);
  }
  /* Highlight survives mode switches (no re-render), search
     swaps, and reloads: restore by journal index. */
  function restoreCursor() {
    var want = null;
    try { want = sessionStorage.getItem(CURSOR_KEY); }
    catch (e) {}
    if (want == null || want === "") return;
    var list = rows();
    for (var i = 0; i < list.length; i++)
      if (list[i].getAttribute("data-index") === want) {
        setCursor(i); return;
      }
    cursor = -1;
  }
  window.hlTxnCursor = {setCursor: setCursor,
    getCursor: function () { return cursor; }, rows: rows};
  document.addEventListener("aledger:content", function () {
    if (window.hlTxnSelection && window.hlTxnSelection.restore)
      window.hlTxnSelection.restore();
    else if (window.hlSelectionSync) window.hlSelectionSync();
    restoreCursor();
  });
  /* Multi-selection (Space/Ctrl/Shift-click/checkbox): shared
     wiring in selection.js, one checkbox-backed set. */
  if (window.hlSelection) {
    var sel = window.hlSelection.wireTransactions(
      rows, {table: $("txn-table"), count: $("bulk-count"),
        setCursor: setCursor,
        getCursor: function () { return cursor; }});
    window.hlSelectionSync = sel.sync;
    window.hlTxnSelection = sel;
  }
  restoreCursor();
  /* Row action icons/shortcuts/delete dialog: txn-actions.js */
  document.addEventListener("click", function (ev) {
    if (!ev.target.closest ||
        !ev.target.closest("#bulk-apply")) return;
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
  document.addEventListener("click", function (ev) {
    if (ev.target.closest && ev.target.closest("#undo-btn"))
      mutate("POST", "/api/entry/undo", {organization: org});
  });

  /* Recategorize preview/confirm (Transactions view) */
  document.addEventListener("click", function (ev) {
    if (!ev.target.closest ||
        !ev.target.closest("#recategorize-preview")) return;
    var recatConfirm = $("recategorize-confirm");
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
  document.addEventListener("click", function (ev) {
    if (!ev.target.closest ||
        !ev.target.closest("#recategorize-confirm")) return;
    mutate("POST", "/api/recategorize", {organization: org,
      dry_run: false, confirm: true,
      all: $("recategorize-all").checked});
  });

  /* Calendar nav/select/fit: static/calendar.js. The h/l/t
     keys below delegate to it when the grid is present. */
  var grid = $("calendar-grid");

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
    "/calendar", "/workflows", "/rules", "/import", "/files"];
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
    else if (ev.key === "G") setCursor(rows().length - 1);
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
          !document.querySelector('[data-view="files"]'))
        return;
      location.href = VIEWS[Number(ev.key) - 1] + "?" + q.toString();
    } else if (ev.key === "h" && window.hlCalendar)
      window.hlCalendar.shift(-1);
    else if (ev.key === "l" && window.hlCalendar)
      window.hlCalendar.shift(1);
    else if (ev.key === "t" && grid && window.hlCalendar)
      window.hlCalendar.today();
  });
  /* #help-close is wired in app.js (focus return to opener). */
})();
