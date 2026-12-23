/* ALedger transaction multi-selection — shared wiring for
   transaction list widgets. One selection set: the row
   checkboxes. Row .selected class, aria-selected, table
   .selection-mode, and the bulk count all mirror it, so
   Space, checkbox, Ctrl-click, and Shift-click range agree.
   Colours: themes.css selected/highlighted vars (the
   Accounts scheme); checkboxes reveal per selection.css. */
(function () {
  "use strict";
  /* Shared tri-state for header select-all checkboxes:
     none / some (indeterminate, aria-checked=mixed) / all,
     over the VISIBLE rows only. Used by Transactions here
     and by Rules/Import/Accounts list headers. */
  function selectAllState(total, selected) {
    if (!total || selected <= 0) return "none";
    return selected >= total ? "all" : "some";
  }
  function syncSelectAll(box, total, selected) {
    if (!box) return;
    var state = selectAllState(total, selected);
    box.checked = state === "all";
    box.indeterminate = state === "some";
    box.setAttribute("aria-checked",
      state === "some" ? "mixed" :
      state === "all" ? "true" : "false");
    box.disabled = !total;
  }
  window.hlSelectAll = {state: selectAllState,
                        sync: syncSelectAll};
  function wireTransactions(rowsIn, opts) {
    var anchor = -1;
    /* Selection persists for the session (journal indices),
       so mode switches, dynamic-search swaps, and reloads
       never drop it. Indices filtered out of the current
       view stay in the set and reappear when they match
       again; bulk/chart read the checked boxes present. */
    var org = document.body.getAttribute(
      "data-organization") || "";
    var KEY = "aledger-txn-selection:" + org;
    var persisted = {};
    try {
      (JSON.parse(sessionStorage.getItem(KEY) || "[]") || [])
        .forEach(function (v) { persisted[String(v)] = true; });
    } catch (e) { persisted = {}; }
    function persist() {
      try {
        sessionStorage.setItem(KEY,
          JSON.stringify(Object.keys(persisted)));
      } catch (e) {}
    }
    function rowKey(r) {
      var b = r.querySelector(".txn-select");
      return b ? String(b.value) :
        r.getAttribute("data-index");
    }
    /* Rows may be a live getter: dynamic search swaps the
       table body, and selection must follow the new rows
       (in Editing mode too), not the detached originals. */
    function rows() {
      return typeof rowsIn === "function" ? rowsIn() : rowsIn;
    }
    function box(i) {
      var r = rows()[i];
      return r && r.querySelector(".txn-select");
    }
    function sync() {
      var n = 0;
      rows().forEach(function (r) {
        var b = r.querySelector(".txn-select");
        var on = !!(b && b.checked);
        var key = rowKey(r);
        if (key != null) {
          if (on) persisted[key] = true;
          else delete persisted[key];
        }
        if (on) n++;
        r.classList.toggle("selected", on);
        r.setAttribute("aria-selected", on ? "true" : "false");
      });
      persist();
      var table = document.getElementById("txn-table") ||
        opts.table;
      if (table)
        table.classList.toggle("selection-mode", n > 0);
      var count = document.getElementById("bulk-count") ||
        opts.count;
      if (count) count.textContent = n + " selected";
      if (table) syncSelectAll(
        table.querySelector("thead .select-all-check"),
        rows().length, n);
      return n;
    }
    function toggle(i) {
      var b = box(i);
      if (!b) return;
      b.checked = !b.checked;
      anchor = i;
      sync();
    }
    function rowIndex(row) { return rows().indexOf(row); }
    document.addEventListener("focusin", function (ev) {
      var row = ev.target.closest &&
        ev.target.closest("#txn-table tbody tr");
      if (row && rowIndex(row) >= 0) opts.setCursor(rowIndex(row));
    });
    document.addEventListener("change", function (ev) {
      if (ev.target.classList &&
          ev.target.classList.contains("select-all-check") &&
          ev.target.closest("#txn-table")) {
        /* Visible page only; off-page persisted selections
           are untouched. Bulk/chart follow via sync + the
           restored event (chart subset scope). */
        var on = ev.target.checked;
        rows().forEach(function (r) {
          var b = r.querySelector(".txn-select");
          if (b) b.checked = on;
        });
        sync();
        document.dispatchEvent(new CustomEvent(
          "aledger-selection-restored",
          {detail: {restored: rows().length}}));
        return;
      }
      if (!ev.target.classList ||
          !ev.target.classList.contains("txn-select")) return;
      var row = ev.target.closest("#txn-table tbody tr");
      if (!row) return;
      anchor = rowIndex(row); opts.setCursor(anchor); sync();
    });
    document.addEventListener("click", function (ev) {
      var row = ev.target.closest &&
        ev.target.closest("#txn-table tbody tr");
      if (!row || rowIndex(row) < 0) return;
      if (ev.target.tagName === "BUTTON" ||
          ev.target.tagName === "A" ||
          ev.target.tagName === "INPUT") return;
      var i = rowIndex(row);
      opts.setCursor(i);
      if (ev.ctrlKey || ev.metaKey) {
        ev.preventDefault(); toggle(i);
      } else if (ev.shiftKey && anchor >= 0) {
        ev.preventDefault();
        var lo = Math.min(anchor, i);
        var hi = Math.max(anchor, i);
        for (var j = lo; j <= hi; j++)
          if (box(j)) box(j).checked = true;
        sync();
      } else anchor = i;
    });
    /* Space toggles the highlighted row: never while typing,
       never on a link/button (Space activates those), no
       modifiers; focus/highlight stay put for arrow+Space. */
    document.addEventListener("keydown", function (ev) {
      if (!window.hlKeys || !window.hlKeys.isSpaceToggle(ev) ||
          !rows().length || opts.getCursor() < 0 ||
          window.hlKeys.isTyping(ev.target) ||
          window.hlKeys.isInteractive(ev.target)) return;
      var help = document.getElementById("help-overlay");
      var entry = document.getElementById("entry-panel");
      if ((help && help.classList.contains("open")) ||
          (entry && entry.classList.contains("open"))) return;
      ev.preventDefault();
      toggle(opts.getCursor());
    });
    /* Re-apply persisted selection to (possibly swapped-in)
       rows, then sync count/classes/bulk. Chart listens
       for the restored event to refresh its subset scope. */
    function restore() {
      var restored = 0;
      rows().forEach(function (r) {
        var b = r.querySelector(".txn-select");
        var key = rowKey(r);
        if (b && key != null && persisted[key] && !b.checked) {
          b.checked = true; restored++;
        }
      });
      sync();
      if (restored)
        document.dispatchEvent(new CustomEvent(
          "aledger-selection-restored",
          {detail: {restored: restored}}));
      return restored;
    }
    restore();
    return {sync: sync, toggle: toggle, rows: rows,
            restore: restore};
  }
  /* Import header select-all: toggle VISIBLE Include boxes
     (duplicates disabled, attention-filtered rows absent from
     DOM); each row's own change handler updates state/counts. */
  document.addEventListener("change", function (ev) {
    if (!ev.target || ev.target.id !== "import-select-all")
      return;
    document.querySelectorAll(
      "#import-rows .import-include:not(:disabled)")
      .forEach(function (b) {
        if (b.checked !== ev.target.checked) {
          b.checked = ev.target.checked;
          b.dispatchEvent(new Event("change",
            {bubbles: true}));
        }
      });
  });
  window.hlSelection = {wireTransactions: wireTransactions};
})();
