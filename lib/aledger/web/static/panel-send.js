/* ALedger right-panel send-to-main + fullscreen.
   Both right-panel tabs (Chart, Transactions) carry icon
   buttons (web.txn_chart_panel.panel_actions_html):
   - Send: display exactly what the tab shows, full-size in
     the central/main panel, with a Back button restoring
     the previous central content and focus. Chart sends a
     fresh component instance carrying the tab's snapshot
     (same set, categorize, commodity, bar/pie kind);
     Transactions clones the tab's rows as displayed
     (recent list or calendar day list).
   - Fullscreen: Fullscreen API on the tab panel (Esc
     exits natively); graceful fallback overlay when the
     API is unavailable/rejected (Esc or the button exits).
   Shortcuts: Alt+Shift+C chart, Alt+Shift+T transactions,
   Alt+Shift+F fullscreen active tab / central view. */
(function () {
  "use strict";
  var view = null, sentChart = null, opener = null, hidden = [];
  var fallbackEl = null;

  function $(id) { return document.getElementById(id); }
  function toast(msg, err) {
    if (window.hlToast) window.hlToast(msg, err); }
  function stripIds(root) {
    root.removeAttribute("id");
    root.querySelectorAll("[id]").forEach(function (el) {
      el.removeAttribute("id"); }); }
  function iconBtn(label, tip, action) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "panel-action-btn panel-central-btn";
    btn.textContent = label;
    btn.setAttribute("data-tip", tip);
    btn.setAttribute("aria-label", tip);
    btn.addEventListener("click", action);
    return btn; }

  function closeCentral(refocus) {
    if (!view) return;
    if (sentChart && window.hlTxnChart)
      window.hlTxnChart.unregister(sentChart);
    sentChart = null;
    view.remove(); view = null;
    hidden.forEach(function (el) {
      if (el.isConnected) el.hidden = el.dataset.panelWasHidden === "1";
      delete el.dataset.panelWasHidden; });
    hidden = [];
    if (refocus && opener && opener.isConnected) opener.focus();
    opener = null; }
  function openCentral(title, build, openerBtn) {
    var content = $("content");
    if (!content) return null;
    closeCentral(false);
    opener = openerBtn || document.activeElement;
    view = document.createElement("section");
    view.id = "panel-central-view";
    view.className = "panel-central-view";
    view.setAttribute("aria-label", title + " (main panel)");
    var head = document.createElement("div");
    head.className = "panel-central-head";
    var h = document.createElement("h2");
    h.textContent = title;
    var back = iconBtn("← Back",
      "Back to previous main panel (Esc)", function () {
        closeCentral(true); });
    back.classList.add("panel-central-back");
    var full = iconBtn("⛶", "Full-screen " + title.toLowerCase() +
      " (Alt+Shift+F)", function () { toggleFullscreen(view); });
    head.append(back, h, full);
    var body = document.createElement("div");
    body.className = "panel-central-body";
    view.append(head, body);
    hidden = Array.prototype.slice.call(content.children)
      .filter(function (el) { return el !== view; });
    hidden.forEach(function (el) {
      el.dataset.panelWasHidden = el.hidden ? "1" : "0";
      el.hidden = true; });
    content.appendChild(view);
    build(body);
    back.focus();
    return view; }

  function sendChart(openerBtn) {
    var panel = window.hlTxnChart && window.hlTxnChart.panel();
    var root = $("panel-chart-panel");
    if (!panel || !root) { toast("Chart unavailable", true); return; }
    var snap = panel.snapshot();
    /* Exactly the tab's kind, even at full width. */
    snap.override = snap.override || snap.kind;
    openCentral("Chart", function (body) {
      var clone = root.cloneNode(true);
      stripIds(clone);
      clone.classList.add("txn-chart-central");
      clone.hidden = false;
      var actions = clone.querySelector(".panel-actions");
      if (actions) actions.remove();
      body.appendChild(clone);
      sentChart = window.hlTxnChart.create(clone, {
        state: snap, fullState: true,
        onStateChange: window.hlTxnChart.syncFrom});
      window.hlTxnChart.register(sentChart);
      sentChart.render();
      sentChart.refresh(); }, openerBtn); }
  function sendTransactions(openerBtn) {
    var body0 = $("panel-txns-body"), head0 = $("panel-txns-head");
    var scope0 = $("panel-txns-scope");
    if (!body0) { toast("Transactions unavailable", true); return; }
    var title = head0 ? head0.textContent : "Transactions";
    var rows = body0.querySelectorAll(".mini-txn").length;
    openCentral(title, function (body) {
      var scope = document.createElement("p");
      scope.className = "panel-txns-scope";
      scope.textContent = (scope0 ? scope0.textContent : "") +
        (rows ? " · " + rows + " shown" : "");
      var list = document.createElement("div");
      list.className = "panel-central-txns";
      Array.prototype.slice.call(body0.children).forEach(
        function (node) {
          var clone = node.cloneNode(true);
          stripIds(clone);
          list.appendChild(clone); });
      if (!list.children.length) {
        var empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = "No transactions";
        list.appendChild(empty); }
      /* Honour Read-Only/Edit mode like the tab clones do. */
      if (window.hlApp && !window.hlApp.editMode())
        list.querySelectorAll(".txn-actions button")
          .forEach(function (b) { b.disabled = true; });
      body.append(scope, list); }, openerBtn); }

  function exitFallback() {
    if (!fallbackEl) return;
    fallbackEl.classList.remove("panel-fullscreen-fallback");
    fallbackEl = null;
    rerenderCharts(); }
  function enterFallback(el) {
    exitFallback();
    fallbackEl = el;
    el.classList.add("panel-fullscreen-fallback");
    toast("Full-screen unavailable here — showing overlay (Esc exits)");
    rerenderCharts(); }
  function rerenderCharts() {
    requestAnimationFrame(function () {
      if (window.hlTxnChart) {
        [window.hlTxnChart.panel(), sentChart].forEach(
          function (inst) { if (inst) inst.render(); }); } }); }
  function toggleFullscreen(el) {
    if (!el) return;
    if (fallbackEl === el) { exitFallback(); return; }
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(function () {});
      return; }
    if (el.requestFullscreen) {
      var p = el.requestFullscreen();
      if (p && p.catch) p.catch(function () { enterFallback(el); });
    } else enterFallback(el); }
  document.addEventListener("fullscreenchange", rerenderCharts);

  function tabPanel(kind) {
    return document.querySelector(
      '[data-detail-panel="' +
      (kind === "chart" ? "chart" : "chart-txns") + '"]'); }
  function activeKind() {
    if (view) return null;
    var chart = tabPanel("chart");
    if (chart && !chart.hidden) return "chart";
    var txns = tabPanel("chart-txns");
    if (txns && !txns.hidden) return "transactions";
    return "chart"; }
  document.addEventListener("click", function (ev) {
    var send = ev.target.closest &&
      ev.target.closest("[data-panel-send]");
    var full = ev.target.closest &&
      ev.target.closest("[data-panel-fullscreen]");
    if (send) {
      if (send.getAttribute("data-panel-send") === "chart")
        sendChart(send);
      else sendTransactions(send);
    } else if (full) {
      toggleFullscreen(tabPanel(
        full.getAttribute("data-panel-fullscreen"))); } });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") {
      if (fallbackEl) { ev.preventDefault(); exitFallback(); }
      else if (view && !document.fullscreenElement) {
        ev.preventDefault(); closeCentral(true); }
      return; }
    if (!ev.altKey || !ev.shiftKey || ev.ctrlKey || ev.metaKey)
      return;
    var code = ev.code || "";
    if (code === "KeyC" || ev.key === "C") {
      ev.preventDefault(); sendChart(null);
    } else if (code === "KeyT" || ev.key === "T") {
      ev.preventDefault(); sendTransactions(null);
    } else if (code === "KeyF" || ev.key === "F") {
      ev.preventDefault();
      toggleFullscreen(view || tabPanel(activeKind())); } });
  /* Dynamic search replaces #content: a sent view there is
     gone with it; drop stale refs (fresh content shows). */
  document.addEventListener("aledger:content", function () {
    if (view && !view.isConnected) {
      if (sentChart && window.hlTxnChart)
        window.hlTxnChart.unregister(sentChart);
      view = null; sentChart = null; hidden = []; opener = null; } });
  window.hlPanelSend = {sendChart: sendChart,
    sendTransactions: sendTransactions,
    toggleFullscreen: toggleFullscreen,
    closeCentral: closeCentral,
    isCentralOpen: function () { return !!view; }};
})();
