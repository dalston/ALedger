/* Dashboard period-comparison Table/Chart toggle. */
(function () {
  "use strict";
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest &&
      ev.target.closest("[data-compare-view]");
    if (!btn) return;
    var widget = btn.closest(".widget");
    if (!widget) return;
    var view = btn.getAttribute("data-compare-view");
    widget.querySelectorAll("[data-compare-view]").forEach(
      function (b) {
        var on = b === btn;
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
    var table = widget.querySelector(".compare-table");
    var chart = widget.querySelector(".compare-chart-wrap");
    if (table) table.hidden = view !== "table";
    if (chart) chart.hidden = view !== "chart";
  });
})();
