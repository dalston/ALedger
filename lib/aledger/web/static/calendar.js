/* ALedger calendar: cell fit (as many transactions as fit,
   "... +N more" for the rest), day select into the
   right-panel Transactions tab, prev/today/next for both
   month grids and <8-day column ranges. Computation and
   sorting are server-side (services.calendar); this file
   only measures, clips and clones the per-day <template>
   the server rendered. */
(function () {
  "use strict";

  /* Mirror of services.calendar.fit_visible: rows to show
     when `capacity` rows fit, `rendered` were rendered and
     the day holds `total`; one row is reserved for the
     overflow line whenever anything is hidden. */
  function fitCount(total, rendered, capacity) {
    if (capacity <= 0) return 0;
    var visible = Math.min(total, rendered, capacity);
    if (total > visible && visible === capacity) visible -= 1;
    return Math.max(0, visible);
  }
  if (typeof window !== "undefined")
    window.hlCalendar = {fitCount: fitCount};
  if (typeof document === "undefined") return;

  function $(id) { return document.getElementById(id); }
  var grid = $("calendar-grid");
  if (!grid) return;

  /* --- Fit each grid cell's transaction list --- */
  function fitCell(cell) {
    var list = cell.querySelector(".cal-txns");
    var more = cell.querySelector(".cal-more");
    if (!list || !more) return;
    var rows = list.querySelectorAll(".cal-txn");
    var total = Number(cell.getAttribute("data-count") || 0);
    if (!rows.length) { more.hidden = true; return; }
    var rowH = rows[0].offsetHeight || 1;
    var capacity = Math.floor(list.clientHeight / rowH);
    var visible = fitCount(total, rows.length, capacity);
    rows.forEach(function (row, i) {
      row.style.display = i < visible ? "" : "none";
    });
    var hidden = total - visible;
    more.hidden = hidden <= 0;
    if (hidden > 0)
      more.textContent = "… +" + hidden + " more";
  }
  function fitAll() {
    grid.querySelectorAll(".cal-day[data-date]")
      .forEach(fitCell);
  }
  fitAll();
  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(fitAll, 80);
  });
  if (window.ResizeObserver) {
    var ro = new ResizeObserver(function () { fitAll(); });
    ro.observe(grid);
  }

  /* --- Day select: full list in right-panel Transactions --- */
  function selectDay(cell) {
    grid.querySelectorAll(".cal-day,.cal-col")
      .forEach(function (c) {
        var on = c === cell;
        c.classList.toggle("selected", on);
        if (c.hasAttribute("aria-pressed"))
          c.setAttribute("aria-pressed", String(on));
      });
    var date = cell.getAttribute("data-date");
    var body = $("panel-txns-body");
    var tpl = document.querySelector(
      'template[data-cal-day="' + date + '"]');
    if (body) {
      body.replaceChildren();
      if (tpl) body.appendChild(tpl.content.cloneNode(true));
      else {
        var empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = "No transactions";
        body.appendChild(empty);
      }
      /* Cloned icons honour current Read-Only/Edit mode. */
      if (window.hlApp && !window.hlApp.editMode())
        body.querySelectorAll(".txn-actions button")
          .forEach(function (b) { b.disabled = true; });
      var head = $("panel-txns-head");
      if (head) head.textContent = "Transactions — " + date;
      var scope = $("panel-txns-scope");
      if (scope) scope.textContent =
        "All transactions on " + date;
      /* Reuse the shell tab wiring (opens the drawer on
         narrow screens too). */
      var tab = document.querySelector(
        '[data-detail-tab="chart-txns"]');
      if (tab) tab.click();
    }
    var box = $("calendar-day");
    if (box) {
      box.replaceChildren();
      var q = new URLSearchParams(location.search);
      q.set("search", "");
      q.set("period", "day");
      q.set("begin", date);
      q.set("end", date);
      q.delete("month");
      q.delete("offset");
      var link = document.createElement("a");
      link.href = "/transactions?" + q.toString();
      link.textContent =
        "View " + date + " in Transactions →";
      box.appendChild(link);
    }
  }
  grid.querySelectorAll(".cal-day[data-date],.cal-col")
    .forEach(function (cell) {
      cell.addEventListener("click", function (ev) {
        /* Icon buttons inside day columns keep their job. */
        if (ev.target.closest &&
            ev.target.closest(".txn-actions")) return;
        selectDay(cell);
      });
      cell.addEventListener("keydown", function (ev) {
        if (ev.key !== "Enter" && ev.key !== " ") return;
        if (ev.target !== cell) return;
        ev.preventDefault();
        selectDay(cell);
      });
    });

  /* --- Prev / Today / Next ---
     Month grid: shift ?month=. Range (columns or custom
     grid): shift begin/end by the span, keeping filters. */
  function shift(delta) {
    var q = new URLSearchParams(location.search);
    var begin = grid.getAttribute("data-begin");
    var end = grid.getAttribute("data-end");
    var month = grid.getAttribute("data-month");
    var isMonth = begin && month &&
      begin === month + "-01";
    if (isMonth || !begin || !end) {
      var y = parseInt(month.slice(0, 4), 10);
      var m = parseInt(month.slice(5, 7), 10) + delta;
      while (m < 1) { m += 12; y -= 1; }
      while (m > 12) { m -= 12; y += 1; }
      q.set("month", y + "-" + (m < 10 ? "0" : "") + m);
    } else {
      var b = new Date(begin + "T00:00:00");
      var e = new Date(end + "T00:00:00");
      var span = Math.round((e - b) / 86400000) + 1;
      b.setDate(b.getDate() + delta * span);
      e.setDate(e.getDate() + delta * span);
      var iso = function (d) {
        return d.getFullYear() + "-" +
          String(d.getMonth() + 1).padStart(2, "0") + "-" +
          String(d.getDate()).padStart(2, "0"); };
      q.set("begin", iso(b));
      q.set("end", iso(e));
      q.delete("month");
      q.delete("offset");
    }
    location.href = location.pathname + "?" + q.toString();
  }
  function today() {
    var q = new URLSearchParams(location.search);
    q.delete("month");
    q.delete("offset");
    q.delete("begin");
    q.delete("end");
    location.href = location.pathname + "?" + q.toString();
  }
  if ($("calendar-prev")) $("calendar-prev")
    .addEventListener("click", function () { shift(-1); });
  if ($("calendar-next")) $("calendar-next")
    .addEventListener("click", function () { shift(1); });
  if ($("calendar-today")) $("calendar-today")
    .addEventListener("click", today);
  window.hlCalendar.shift = shift;
  window.hlCalendar.today = today;
  window.hlCalendar.fitAll = fitAll;
})();
