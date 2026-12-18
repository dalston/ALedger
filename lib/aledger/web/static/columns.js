/* Draggable column widths for every table + the Rules grid.
   Mouse/touch drag on the header edge, keyboard arrows on the
   focused handle (Shift = coarse), Home/End = min/max,
   double-click resets that column. Persisted per view+table+
   column in localStorage "aledger-col-widths:<view>:<table>:
   <col>"; Settings Appearance resets all. Min 48px, max
   720px; tables scroll inside their wrap, never the page. */
(function () {
  "use strict";
  var MIN = 48, MAX = 720;
  function key(tableId, col) {
    return "aledger-col-widths:" +
      (document.body.getAttribute("data-view") || location.pathname) +
      ":" + tableId + ":" + col;
  }
  function load(tableId, col) {
    try {
      var v = parseFloat(localStorage.getItem(key(tableId, col)));
      return isNaN(v) ? null : Math.min(MAX, Math.max(MIN, v));
    } catch (e) { return null; }
  }
  function save(tableId, col, w) {
    try {
      if (w == null) localStorage.removeItem(key(tableId, col));
      else localStorage.setItem(key(tableId, col), String(w));
    } catch (e) { /* private mode */ }
  }
  function resetAll() {
    try {
      Object.keys(localStorage)
        .filter(function (k) {
          return k.indexOf("aledger-col-widths:") === 0;
        })
        .forEach(function (k) { localStorage.removeItem(k); });
    } catch (e) { /* ignore */ }
    location.reload();
  }
  function makeHandle(label, get, set, reset) {
    var h = document.createElement("button");
    h.type = "button";
    h.className = "col-handle";
    h.setAttribute("aria-label",
      "Resize " + label + " column (arrows, double-click reset)");
    h.title = "Drag to resize · arrows · double-click resets";
    h.addEventListener("pointerdown", function (ev) {
      ev.preventDefault();
      var startX = ev.clientX, startW = get();
      document.body.classList.add("col-dragging");
      function move(e) {
        set(Math.min(MAX, Math.max(MIN,
          startW + e.clientX - startX)), false);
      }
      function up(e) {
        document.removeEventListener("pointermove", move);
        document.removeEventListener("pointerup", up);
        document.body.classList.remove("col-dragging");
        set(Math.min(MAX, Math.max(MIN,
          startW + e.clientX - startX)), true);
      }
      document.addEventListener("pointermove", move);
      document.addEventListener("pointerup", up);
    });
    h.addEventListener("keydown", function (ev) {
      var step = ev.shiftKey ? 40 : 10, w = get();
      if (ev.key === "ArrowRight") w += step;
      else if (ev.key === "ArrowLeft") w -= step;
      else if (ev.key === "Home") w = MIN;
      else if (ev.key === "End") w = MAX;
      else return;
      ev.preventDefault();
      set(Math.min(MAX, Math.max(MIN, w)), true);
    });
    h.addEventListener("dblclick", function (ev) {
      ev.preventDefault(); reset();
    });
    h.addEventListener("click", function (ev) {
      ev.stopPropagation(); ev.preventDefault();
    });
    return h;
  }
  function initTable(table, ti) {
    if (table.dataset.colInit) return;
    var heads = table.querySelectorAll("thead th");
    if (!heads.length) return;
    table.dataset.colInit = "1";
    table.classList.add("col-resizable");
    var tableId = table.id || ("table-" + ti);
    var colgroup = document.createElement("colgroup");
    heads.forEach(function (th, ci) {
      var col = document.createElement("col");
      /* Fixed gutter columns (transaction action tray): width
         pinned, no drag handle, saved widths ignored. */
      if (th.dataset.noResize) {
        col.style.width = (th.dataset.fixedWidth || 52) + "px";
        colgroup.appendChild(col);
        return;
      }
      var saved = load(tableId, ci);
      if (saved) col.style.width = saved + "px";
      colgroup.appendChild(col);
      th.classList.add("col-head");
      var label = th.textContent.trim() || ("column " + (ci + 1));
      th.appendChild(makeHandle(label,
        function () { return th.getBoundingClientRect().width; },
        function (w, persist) {
          col.style.width = w + "px";
          if (persist) save(tableId, ci, w);
        },
        function () {
          col.style.width = ""; save(tableId, ci, null);
        }));
    });
    table.insertBefore(colgroup, table.firstChild);
  }
  function initRules() {
    var head = document.querySelector(".rules-head");
    if (!head || head.dataset.colInit) return;
    head.dataset.colInit = "1";
    var cells = head.querySelectorAll(":scope > span");
    /* Resizable: Pattern (1) and Account (2) grid tracks. */
    [1, 2].forEach(function (ci) {
      var cell = cells[ci];
      if (!cell) return;
      cell.style.position = "relative";
      var saved = load("rules-grid", ci);
      function apply(w) {
        var p = load("rules-grid", 1), a = load("rules-grid", 2);
        document.documentElement.style.setProperty(
          "--rules-pattern-w", p ? p + "px" : "1.35fr");
        document.documentElement.style.setProperty(
          "--rules-account-w", a ? a + "px" : "1fr");
        if (w != null) { /* live drag preview via vars */ }
      }
      if (saved) apply(saved);
      cell.appendChild(makeHandle(
        cell.textContent.trim() || "rules",
        function () { return cell.getBoundingClientRect().width; },
        function (w, persist) {
          document.documentElement.style.setProperty(
            ci === 1 ? "--rules-pattern-w" : "--rules-account-w",
            w + "px");
          if (persist) save("rules-grid", ci, w);
        },
        function () {
          save("rules-grid", ci, null); apply(null);
        }));
    });
  }
  function init() {
    document.querySelectorAll("table").forEach(initTable);
    initRules();
  }
  init();
  new MutationObserver(function () { init(); })
    .observe(document.body, {childList: true, subtree: true});
  window.hlColumns = {resetAll: resetAll, MIN: MIN, MAX: MAX};
})();
