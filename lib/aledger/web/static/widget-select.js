/* ALedger dashboard widget background selection.
   Clicking/tapping a widget's background (data-widget-scope
   from web.widget_scope) selects it (.selected +
   aria-pressed, visible ring in chart-links.css) and shows
   the whole widget's transactions in the right panel:
   Chart or Transactions, whichever is open; neither open
   -> Chart (Transactions until the Chart tab exists).
   Inner links/buttons/inputs keep their own behaviour —
   the boundary is the INTERACTIVE closest() check below,
   so chart elements inside a widget route as elements,
   the expand button expands, account links navigate.
   Clicking another widget switches; Esc or empty centre
   background deselects (panel scope stays as last shown).
   Keyboard: widget is tabindex=0; Enter/Space on the
   widget itself selects. Text-selection drags and
   modifier clicks never select. */
(function () {
  "use strict";
  var INTERACTIVE = "a,button,input,select,textarea,label," +
    "summary,[contenteditable],.txn-actions";
  var status = document.createElement("div");
  status.className = "visually-hidden";
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  document.body.appendChild(status);

  function deselectWidget() {
    document.querySelectorAll(
      ".widget.selected[data-widget-scope]").forEach(
      function (w) {
        w.classList.remove("selected");
        w.setAttribute("aria-pressed", "false");
      });
  }
  function selectWidget(widget) {
    var scope = null;
    try {
      scope = JSON.parse(
        widget.getAttribute("data-widget-scope") || "null");
    } catch (e) { scope = null; }
    if (!scope) return false;
    deselectWidget();
    widget.classList.add("selected");
    widget.setAttribute("aria-pressed", "true");
    status.textContent = scope.label +
      " widget selected — transactions in the right panel";
    if (window.hlRightPanel)
      window.hlRightPanel.openChartOrTransactions(scope);
    else if (scope.href) location.href = scope.href;
    return true;
  }
  function widgetFor(ev) {
    if (!ev.target.closest) return null;
    var widget = ev.target.closest(
      ".widget[data-widget-scope]");
    if (!widget) return null;
    var inner = ev.target.closest(INTERACTIVE);
    if (inner && widget.contains(inner)) return null;
    return widget;
  }

  document.addEventListener("click", function (ev) {
    if (ev.button !== 0 || ev.altKey || ev.shiftKey ||
        ev.ctrlKey || ev.metaKey) return;
    var widget = widgetFor(ev);
    if (widget) {
      var sel = window.getSelection && window.getSelection();
      if (sel && !sel.isCollapsed) return; /* text select */
      selectWidget(widget);
      return;
    }
    /* Empty centre background deselects (not tables/forms/
       chart panel, whose clicks mean something else). */
    if (ev.target.closest && ev.target.closest("#content") &&
        !ev.target.closest(INTERACTIVE) &&
        !ev.target.closest("table,form,#txn-chart-panel"))
      deselectWidget();
  });

  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") {
      /* Accumulation Esc is chart-links.js (capture, stops
         propagation); overlays/drawers keep their Esc. */
      if (window.hlChartRouting &&
          window.hlChartRouting.accumulating()) return;
      if (document.querySelector(
            "#help-overlay.open, #entry-panel.open")) return;
      if (/(^| )(nav|accounts|detail)-open( |$)/.test(
            document.body.className)) return;
      if (document.querySelector(".widget.selected")) {
        deselectWidget();
        status.textContent = "Widget deselected";
      }
      return;
    }
    if ((ev.key === "Enter" || ev.key === " ") &&
        !ev.altKey && ev.target.closest) {
      var widget = ev.target.closest(
        ".widget[data-widget-scope]");
      if (widget && ev.target === widget) {
        ev.preventDefault();
        selectWidget(widget);
      }
    }
  });
  window.hlWidgetSelect = {selectWidget: selectWidget,
    deselectWidget: deselectWidget, widgetFor: widgetFor};
})();
