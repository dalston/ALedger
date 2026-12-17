/* ALedger transaction multi-selection — shared wiring for
   transaction list widgets. One selection set: the row
   checkboxes. Row .selected class, aria-selected, table
   .selection-mode, and the bulk count all mirror it, so
   Space, checkbox, Ctrl-click, and Shift-click range agree.
   Colours: themes.css selected/highlighted vars (the
   Accounts scheme); checkboxes reveal per selection.css. */
(function () {
  "use strict";
  function wireTransactions(rows, opts) {
    var anchor = -1;
    function box(i) {
      return rows[i] && rows[i].querySelector(".txn-select");
    }
    function sync() {
      var n = 0;
      rows.forEach(function (r) {
        var b = r.querySelector(".txn-select");
        var on = !!(b && b.checked);
        if (on) n++;
        r.classList.toggle("selected", on);
        r.setAttribute("aria-selected", on ? "true" : "false");
      });
      if (opts.table)
        opts.table.classList.toggle("selection-mode", n > 0);
      if (opts.count) opts.count.textContent = n + " selected";
      return n;
    }
    function toggle(i) {
      var b = box(i);
      if (!b) return;
      b.checked = !b.checked;
      anchor = i;
      sync();
    }
    rows.forEach(function (row, i) {
      row.addEventListener("focus", function () {
        opts.setCursor(i);
      });
      var b = box(i);
      if (b) b.addEventListener("change", function () {
        anchor = i; opts.setCursor(i); sync();
      });
      row.addEventListener("click", function (ev) {
        if (ev.target.tagName === "BUTTON" ||
            ev.target.tagName === "A" ||
            ev.target.tagName === "INPUT") return;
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
    });
    /* Space toggles the highlighted row: never while typing,
       never on a link/button (Space activates those), no
       modifiers; focus/highlight stay put for arrow+Space. */
    document.addEventListener("keydown", function (ev) {
      if (!window.hlKeys || !window.hlKeys.isSpaceToggle(ev) ||
          !rows.length || opts.getCursor() < 0 ||
          window.hlKeys.isTyping(ev.target) ||
          window.hlKeys.isInteractive(ev.target)) return;
      var help = document.getElementById("help-overlay");
      var entry = document.getElementById("entry-panel");
      if ((help && help.classList.contains("open")) ||
          (entry && entry.classList.contains("open"))) return;
      ev.preventDefault();
      toggle(opts.getCursor());
    });
    sync();
    return {sync: sync, toggle: toggle};
  }
  window.hlSelection = {wireTransactions: wireTransactions};
})();
