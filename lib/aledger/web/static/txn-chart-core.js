/* ALedger transaction chart core — pure helpers + SVG
   rendering for the one chart component (state/fetch/wiring:
   txn-chart.js; markup: web.txn_chart_panel; data:
   GET /api/transactions/chart). The charted set is always
   well-defined: filtered (period + accounts + search +
   uncategorized-only) or the checkbox-selected subset; the
   scope line names it. Account rows carry chart-link +
   data-account so chart-links.js accumulate and
   account-colors.js apply. Text only via textContent. */
(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  var PALETTE = ["var(--blue)", "var(--green)", "var(--orange)",
    "var(--magenta)", "var(--cyan)", "var(--yellow)", "var(--red)",
    "var(--teal)", "var(--accent)"];
  var ICONS = {
    bar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true" focusable="false"><path d="M4 4v16h16"/><path d="M8 16v-5M12 16V8M16 16v-8"/></svg>',
    pie: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M12 3v9l7.8 4.5A10 10 0 1 1 12 3Z"/><path d="M15.5 2.8A10 10 0 0 1 21.2 8.5L12 12Z"/></svg>'};

  /* The API envelope is {organization, chart:{rows,...}}.
     Reading rows off the envelope was the flash-and-vanish
     bug: the initial embedded chart rendered, then refresh
     replaced it with an empty set. Accept both shapes. */
  function unwrapChart(payload) {
    if (payload && typeof payload === "object" &&
        payload.chart && typeof payload.chart === "object")
      return payload.chart;
    return (payload && typeof payload === "object") ? payload : {};
  }
  /* Mirror of web.txn_chart_panel.scope_text. */
  function scopeText(scope, totalDisplay) {
    scope = scope || {};
    var count = scope.count;
    var parts = [(scope.selected ? "Selected " : "Filtered ") +
      (count == null ? "transactions"
        : count + (count === 1 ? " transaction" : " transactions"))];
    if (scope.selected) parts.push("checkbox selection");
    var label = scope.period_label || [scope.begin, scope.end]
      .filter(Boolean).join(" – ");
    if (label) parts.push(label);
    else if (scope.period) parts.push(scope.period);
    if (scope.accounts && scope.accounts.length)
      parts.push("accounts: " + scope.accounts.join(", "));
    if (scope.search) parts.push('search: "' + scope.search + '"');
    if (scope.uncategorized) parts.push("uncategorized only");
    if (totalDisplay) parts.push("total " + totalDisplay);
    return parts.join(" · ");
  }
  /* Pie only when it reads at a glance: not a date series,
     2..7 slices, room for pie + legend. This is only the
     INITIAL decision (resolveKind): the right panel is
     ~320px wide, so re-deciding on every render flipped a
     user-chosen pie back to bar whenever anything reset
     the override or the width/row count crossed a line —
     the pie flashed away right after rendering. */
  function autoKind(list, categorize, width) {
    return categorize !== "date" && list.length >= 2 &&
      list.length <= 7 && width >= 560 ? "pie" : "bar";
  }
  /* Sticky kind state machine. state: {kind, override,
     established}. A user override always wins; once a kind
     is established (first visible render with real data)
     it never flips on refresh, tab switch, resize,
     search swap, selection, or categorize change — only
     the kind toggle changes it. Hidden (width 0) and
     empty renders are provisional and establish nothing,
     so a chart first rendered in a hidden tab still gets
     its auto decision when actually shown. */
  function resolveKind(state, list, categorize, width) {
    if (state.override)
      return {kind: state.override, established: true};
    if (state.established && state.kind)
      return {kind: state.kind, established: true};
    if (!width || width <= 0 || !list || list.length < 2)
      return {kind: state.kind || "bar", established: false};
    return {kind: autoKind(list, categorize, width),
            established: true};
  }
  var pure = {unwrapChart: unwrapChart, scopeText: scopeText,
              autoKind: autoKind, resolveKind: resolveKind,
              ICONS: ICONS};
  if (typeof module !== "undefined" && module.exports) {
    module.exports = pure; return;
  }
  if (typeof document === "undefined") return;

  function num(row) {
    var v = parseFloat(row.value); return isFinite(v) ? v : 0; }
  function display(row) {
    return row.display != null ? String(row.display)
      : String(row.value != null ? row.value : ""); }
  function shareText(row, totalAbs) {
    var s = row.share != null ? parseFloat(row.share) : NaN;
    var pct = isFinite(s) ? (s <= 1 ? s * 100 : s)
      : (totalAbs > 0 ? Math.abs(num(row)) / totalAbs * 100 : 0);
    return (Math.round(pct * 10) / 10).toString()
      .replace(/\.0$/, "") + "%"; }
  function svgEl(name, attrs, text) {
    var el = document.createElementNS(NS, name);
    Object.keys(attrs || {}).forEach(function (k) {
      el.setAttribute(k, attrs[k]); });
    if (text != null) el.textContent = text;
    return el; }
  function truncate(text, width) {
    var max = Math.max(4, Math.floor(width / 7));
    text = String(text == null ? "" : text);
    return text.length > max ? text.slice(0, max - 1) + "…" : text; }

  /* ctx: {root, body, legend, list, kind, categorize,
     isAccountRow(row), drillHref(row)} */
  function renderChart(ctx) {
    var list = ctx.list, body = ctx.body, legend = ctx.legend;
    var totalAbs = list.reduce(function (s, r) {
      return s + Math.abs(num(r)); }, 0);
    function fillFor(row, i) {
      /* --acct-bg (account-colors.js) inherits to the shape;
         palette is the fallback before/without it. */
      return ctx.isAccountRow(row)
        ? "var(--acct-bg, " + PALETTE[i % PALETTE.length] + ")"
        : PALETTE[i % PALETTE.length]; }
    function ariaFor(row) {
      return (row.label || "") + ": " + display(row) + " (" +
        shareText(row, totalAbs) + ") — view transactions"; }
    function decorateLink(a, row) {
      a.setAttribute("href", ctx.drillHref(row));
      a.setAttribute("aria-label", ariaFor(row));
      a.setAttribute("tabindex", "0");
      if (ctx.isAccountRow(row)) {
        a.setAttribute("class", "chart-link txn-chart-link");
        a.setAttribute("data-account", row.account);
        ["begin", "end"].forEach(function (k) {
          var v = ctx.root.getAttribute("data-" + k);
          if (v) a.setAttribute("data-" + k, v); });
      } else a.setAttribute("class", "drill-link txn-chart-link");
      return a; }
    body.replaceChildren();
    if (legend) legend.replaceChildren();
    if (!list.length) {
      /* Empty set: panel stays, scope line explains why. */
      var empty = document.createElement("p");
      empty.className = "txn-chart-empty";
      empty.textContent = "No transactions to chart for this set. " +
        "Widen the period or clear filters/search.";
      body.appendChild(empty); return; }
    if (ctx.kind === "pie") renderPie(); else renderBar();

    function renderBar() {
      var width = Math.max(280, body.clientWidth ||
        ctx.root.clientWidth || 640);
      var labelW = Math.min(220, Math.max(96, width * 0.34));
      var valueW = width < 560 ? 104 : 150;
      var barArea = Math.max(40, width - labelW - valueW);
      var rowH = 34, height = Math.max(rowH, list.length * rowH);
      var max = list.reduce(function (m, r) {
        return Math.max(m, Math.abs(num(r))); }, 0);
      var svg = svgEl("svg", {class: "txn-chart-svg",
        viewBox: "0 0 " + width + " " + height, role: "group",
        "aria-label": "Bar chart by " + ctx.categorize});
      list.forEach(function (row, i) {
        var y = i * rowH;
        var barW = max > 0 ? Math.abs(num(row)) / max * barArea : 0;
        var a = decorateLink(svgEl("a", {focusable: "true"}), row);
        a.appendChild(svgEl("title", null, ariaFor(row)));
        a.appendChild(svgEl("text", {class: "txn-chart-label", x: 0,
          y: y + 21}, truncate(row.label, labelW - 8)));
        var rect = svgEl("rect", {class: "bar txn-chart-bar",
          x: labelW, y: y + 6, width: Math.max(barW, 2),
          height: 20, rx: 4});
        rect.style.fill = fillFor(row, i);
        a.appendChild(rect);
        a.appendChild(svgEl("text", {class: "txn-chart-value",
          x: labelW + Math.max(barW, 2) + 8, y: y + 21},
          truncate(display(row) + " · " + shareText(row, totalAbs),
            valueW)));
        svg.appendChild(a); });
      body.appendChild(svg); }
    function slicePath(cx, cy, r, a0, a1) {
      var x0 = cx + r * Math.cos(a0), y0 = cy + r * Math.sin(a0);
      var x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
      var large = a1 - a0 > Math.PI ? 1 : 0;
      return "M" + cx + " " + cy + "L" + x0 + " " + y0 + "A" + r +
        " " + r + " 0 " + large + " 1 " + x1 + " " + y1 + "Z"; }
    function renderPie() {
      var width = Math.max(240, body.clientWidth ||
        ctx.root.clientWidth || 560);
      var size = Math.min(width, 360), c = size / 2, r = c - 8;
      var svg = svgEl("svg", {class: "txn-chart-svg txn-chart-pie",
        viewBox: "0 0 " + size + " " + size, role: "group",
        "aria-label": "Pie chart by " + ctx.categorize});
      var angle = -Math.PI / 2;
      list.forEach(function (row, i) {
        var frac = totalAbs > 0 ? Math.abs(num(row)) / totalAbs : 0;
        if (frac > 0) {
          var a = decorateLink(svgEl("a", {focusable: "true"}), row);
          a.appendChild(svgEl("title", null, ariaFor(row)));
          var shape = frac >= 0.999
            ? svgEl("circle", {class: "txn-chart-slice",
                cx: c, cy: c, r: r})
            : svgEl("path", {class: "txn-chart-slice",
                d: slicePath(c, c, r, angle,
                  angle + frac * Math.PI * 2)});
          shape.style.fill = fillFor(row, i);
          a.appendChild(shape); svg.appendChild(a); }
        angle += frac * Math.PI * 2;
        var item = decorateLink(document.createElement("a"), row);
        item.classList.add("txn-chart-legend-item");
        var swatch = document.createElement("span");
        swatch.className = "txn-chart-swatch";
        swatch.style.background = fillFor(row, i);
        var text = document.createElement("span");
        text.textContent = (row.label || "") + " — " + display(row) +
          " · " + shareText(row, totalAbs);
        item.append(swatch, text); legend.appendChild(item); });
      body.appendChild(svg); }
  }
  window.hlTxnChartCore = {unwrapChart: unwrapChart,
    scopeText: scopeText, autoKind: autoKind,
    resolveKind: resolveKind, ICONS: ICONS,
    renderChart: renderChart};
})();
