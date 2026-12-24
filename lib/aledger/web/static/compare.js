/* Dashboard period-comparison Chart/Table toggle.
   Chart is the server-rendered default; Table is secondary.
   The choice is remembered per section in localStorage
   (aledger-compare-view:<section-id>, e.g. compare-months)
   and reapplied after live content swaps. */
(function () {
  "use strict";
  var PREFIX = "aledger-compare-view:";
  function key(sectionId) { return PREFIX + sectionId; }
  function valid(view) {
    return view === "chart" || view === "table" ? view : null;
  }
  function stored(sectionId) {
    try {
      return valid(localStorage.getItem(key(sectionId)));
    } catch (e) { return null; }
  }
  function remember(sectionId, view) {
    try { localStorage.setItem(key(sectionId), view); }
    catch (e) { /* private mode: choice lasts this page */ }
  }
  function apply(section, view) {
    view = valid(view) || "chart";
    section.querySelectorAll("[data-compare-view]").forEach(
      function (b) {
        var on = b.getAttribute("data-compare-view") === view;
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
    var table = section.querySelector(".compare-table");
    var chart = section.querySelector(".compare-chart-wrap");
    if (table) table.hidden = view !== "table";
    if (chart) chart.hidden = view !== "chart";
    return view;
  }
  function init(root) {
    (root || document)
      .querySelectorAll("[data-compare-section]")
      .forEach(function (section) {
        var id = section.getAttribute("data-compare-section");
        apply(section, stored(id) || "chart");
      });
  }
  if (typeof window !== "undefined") {
    window.hlComparePure = {key: key, valid: valid,
      stored: stored, apply: apply, init: init};
  }
  if (typeof document === "undefined") return;
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest &&
      ev.target.closest("[data-compare-view]");
    if (!btn) return;
    var section = btn.closest("[data-compare-section]");
    if (!section) return;
    var view = apply(section,
      btn.getAttribute("data-compare-view"));
    remember(section.getAttribute("data-compare-section"),
             view);
  });
  document.addEventListener("aledger:content", function () {
    init(document);
  });
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      init(document);
    });
  } else {
    init(document);
  }
})();
