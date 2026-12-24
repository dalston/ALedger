/* Transaction chart: toolbar + right-panel tab, shared state. Refresh never blanks first, stale response dropped, never vanish on error; survives dynamic-search #content swap. Kind is sticky (core.resolveKind): once shown or user-chosen, pie/bar never flips on refresh, tab switch, resize, search, selection, categorize, or sync — only the kind toggle changes it. Sync shares preferences (categorize/commodity/user kind), never scope/data, so one instance cannot clobber another's set or pie. */
(function () {
  "use strict";
  var core = window.hlTxnChartCore;
  if (!core) return;

  function create(root, opts) {
    opts = opts || {};
    var bySel = root.querySelector(".txn-chart-by");
    var kindBtn = root.querySelector(".txn-chart-kind");
    var commSel = root.querySelector(".txn-chart-commodity");
    var body = root.querySelector(".txn-chart-body");
    var legend = root.querySelector(".txn-chart-legend");
    var scopeEl = root.querySelector(".txn-chart-scope");
    var state = {data: {}, kind: "bar", override: null, seq: 0,
                 established: false,
                 selected: 0, open: !root.hidden, dirty: false,
                 userCategorize: false};
    try {
      state.data = JSON.parse(
        root.querySelector(".txn-chart-data").textContent) || {};
    } catch (e) { state.data = {}; }
    function rows() {
      return Array.isArray(state.data.rows) ? state.data.rows : []; }
    function categorize() {
      return (bySel && bySel.value) ||
        state.data.categorize || "account"; }
    function isAccountRow(row) {
      return categorize() === "account" && !!row.account; }
    function drillHref(row) {
      var q = new URLSearchParams();
      ["organization", "period", "offset"].forEach(function (k) {
        var v = root.getAttribute("data-" + k);
        if (v) q.set(k, v); });
      var begin = root.getAttribute("data-begin");
      var end = root.getAttribute("data-end");
      var month = root.getAttribute("data-month");
      if (isAccountRow(row)) q.append("account", row.account);
      else if (categorize() === "date" && (row.begin || row.end)) {
        begin = row.begin || null; end = row.end || null; month = null;
      } else q.set("search", row.label != null ? String(row.label) : "");
      if (begin) q.set("begin", begin);
      if (end) q.set("end", end);
      if (!begin && !end && month) q.set("month", month);
      return "/transactions?" + q.toString(); }
    function syncCommodity() {
      if (!commSel) return;
      var list = Array.isArray(state.data.commodities)
        ? state.data.commodities.map(String) : [];
      var current = commSel.value || state.data.commodity || "";
      if (current && list.indexOf(String(current)) < 0)
        list.push(String(current));
      commSel.replaceChildren();
      list.forEach(function (c) {
        var opt = document.createElement("option");
        opt.value = c; opt.textContent = c;
        opt.selected = c === String(current);
        commSel.appendChild(opt); });
      commSel.hidden = list.length <= 1; }
    function scopeLine() {
      var scope = state.data.scope || {};
      if (scope.count == null)
        scope = Object.assign({}, scope, {
          selected: state.selected > 0 || !!state.data.selected,
          count: state.data.scope_count != null ? state.data.scope_count
            : (state.data.count != null ? state.data.count : rows().length)});
      var line = core.scopeText(scope, state.data.total_display ||
        (state.data.total != null && state.data.total !== ""
          ? String(state.data.total) : ""));
      return state.scopeLabel ? state.scopeLabel + " · " + line : line; }
    function render() {
      var list = rows();
      var resolved = core.resolveKind(state, list,
        categorize(), root.clientWidth);
      state.kind = resolved.kind;
      state.established = resolved.established;
      var other = state.kind === "pie" ? "bar" : "pie";
      if (kindBtn) {
        kindBtn.innerHTML = core.ICONS[other];
        var tip = "Switch to " + other + " chart";
        kindBtn.setAttribute("data-tip", tip);
        kindBtn.setAttribute("aria-label", tip);
        kindBtn.setAttribute("data-kind", state.kind); }
      if (bySel && state.data.categorize && !state.userCategorize &&
          bySel.value !== state.data.categorize)
        bySel.value = state.data.categorize;
      syncCommodity();
      if (scopeEl) scopeEl.textContent = scopeLine();
      core.renderChart({root: root, body: body, legend: legend,
        list: list, kind: state.kind, categorize: categorize(),
        isAccountRow: isAccountRow, drillHref: drillHref}); }
    function selectedIndices() {
      return Array.prototype.slice.call(
        document.querySelectorAll(".txn-select:checked"))
        .map(function (box) { return box.value; })
        .filter(function (v) { return /^\d+$/.test(v); }); }
    function refresh() {
      var indices = selectedIndices();
      state.selected = indices.length;
      var url = new URL(root.getAttribute("data-chart-url") ||
        "/api/transactions/chart", location.origin);
      url.searchParams.set("categorize", categorize());
      if (commSel && commSel.value)
        url.searchParams.set("commodity", commSel.value);
      if (indices.length)
        url.searchParams.set("indices", indices.join(","));
      else if (state.scopeIndices && state.scopeIndices.length)
        url.searchParams.set("indices", state.scopeIndices.join(","));
      else url.searchParams.delete("indices");
      var seq = ++state.seq;
      var path = url.pathname + "?" + url.searchParams.toString();
      if (!window.hlApi) { render(); return Promise.resolve(); }
      root.setAttribute("aria-busy", "true");
      function failUpdate(err) {
        /* Keep the last good chart (kind included). */
        root.removeAttribute("aria-busy");
        if (scopeEl) scopeEl.textContent = scopeLine() +
          " · update failed: " + (err && err.message || err);
        if (window.hlToast) window.hlToast("Chart failed to load", true);
      }
      return window.hlApi("GET", path).then(function (data) {
        if (seq !== state.seq) return;
        var chart = core.unwrapChart(data);
        /* A payload with no rows array is malformed, not a
           legitimately empty set (that carries rows: []):
           keep the rendered chart instead of blanking it. */
        if (!chart || !Array.isArray(chart.rows)) {
          failUpdate("unexpected chart data"); return; }
        root.removeAttribute("aria-busy");
        state.data = chart;
        state.dirty = false;
        render();
      }).catch(function (err) {
        if (seq !== state.seq) return;
        failUpdate(err);
      }); }
    function notify() {
      if (opts.onStateChange) opts.onStateChange(api); }
    function setOpen(open) {
      state.open = !!open;
      root.hidden = !open;
      if (opts.toggleBtn) {
        opts.toggleBtn.setAttribute("aria-expanded", String(open));
        var tip = (open ? "Hide" : "Show") + " transaction chart (C)";
        opts.toggleBtn.setAttribute("data-tip", tip);
        opts.toggleBtn.setAttribute("aria-label", tip); }
      if (open) { render(); refresh(); } }
    function snapshot() {
      return {categorize: categorize(),
        commodity: commSel ? commSel.value : "",
        override: state.override, kind: state.kind,
        established: state.established,
        open: state.open, data: state.data,
        chartUrl: root.getAttribute("data-chart-url")}; }
    /* full: adopt the snapshot's set too (send-to-main
       clone). Default (sync / search-swap rewire): share
       preferences only — never another instance's data or
       scope URL, and a source with no user kind choice
       (override null, e.g. auto pie at full width) must
       not clear this instance's chosen/established kind;
       that echo flipped the right-panel pie to bar. */
    function applyState(snap, full) {
      if (!snap) return;
      if (full && snap.data) state.data = snap.data;
      if (snap.override) {
        state.override = snap.override;
        state.kind = snap.override; state.established = true;
      } else if (full) {
        state.override = null;
        if (snap.kind) {
          state.kind = snap.kind;
          state.established = !!snap.established; }
      } else if (!state.established && snap.kind &&
                 snap.established) {
        /* Fresh instance (search-swap rewire, never shown):
           inherit the established kind so pie survives the
           swap; an established instance keeps its own. */
        state.kind = snap.kind; state.established = true;
      }
      if (snap.categorize && bySel) {
        bySel.value = snap.categorize; state.userCategorize = true; }
      if (snap.commodity && commSel) commSel.value = snap.commodity;
      if (full && snap.chartUrl)
        root.setAttribute("data-chart-url", snap.chartUrl);
      render(); }
    function setFilterSource(sourceRoot) {
      
      ["data-chart-url", "data-organization", "data-period",
       "data-offset", "data-begin", "data-end", "data-month"]
        .forEach(function (k) {
          var v = sourceRoot.getAttribute(k);
          if (v) root.setAttribute(k, v);
          else root.removeAttribute(k); });
      /* The fresh filter set supersedes any widget scope:
         stale indices/label would chart the wrong set. */
      state.scopeIndices = null; state.scopeLabel = null;
      state.dirty = true; }
    function setScope(scope) { if (!scope) return;
      var url = new URL("/api/transactions/chart", location.origin);
      var org = root.getAttribute("data-organization");
      if (org) url.searchParams.set("organization", org);
      (scope.accounts || []).forEach(function (a) { url.searchParams.append("account", a); });
      ["search","begin","end","period","offset","month"].forEach(function (k) {
        if (scope[k]) url.searchParams.set(k, scope[k]); });
      if (scope.uncategorized) url.searchParams.set("uncategorized", "1");
      state.scopeIndices = Array.isArray(scope.indices) ? scope.indices.map(String) : null;
      state.scopeLabel = scope.label || null;
      root.setAttribute("data-chart-url", url.pathname + "?" + url.searchParams.toString());
      state.dirty = true; }
    var api = {root: root, render: render, refresh: refresh, setScope: setScope,
      open: function () { setOpen(true); },
      close: function () { setOpen(false); },
      toggle: function () { setOpen(!state.open); },
      isOpen: function () { return state.open && !root.hidden; },
      isVisible: function () {
        return !root.hidden && !root.closest("[hidden]") &&
          root.clientWidth > 0; },
      snapshot: snapshot, applyState: applyState,
      setFilterSource: setFilterSource,
      markDirty: function () { state.dirty = true; },
      isDirty: function () { return state.dirty; }};
    if (opts.state) applyState(opts.state, !!opts.fullState);
    [bySel, commSel].forEach(function (sel) {
      if (sel) sel.addEventListener("change", function () {
        /* Categorize/commodity never resets the kind: that
           nulling flipped a chosen pie back to auto (bar
           in the narrow right panel) on the next render. */
        if (sel === bySel) state.userCategorize = true;
        notify();
        if (api.isVisible() || state.open) refresh();
        else state.dirty = true; }); });
    if (kindBtn) kindBtn.addEventListener("click", function () {
      state.override = state.kind === "pie" ? "bar" : "pie";
      state.established = true;
      render(); notify(); });
    if (opts.toggleBtn)
      opts.toggleBtn.addEventListener("click", function () {
        setOpen(!state.open); notify(); });
    render(); 
    return api;
  }

  
  var instances = [];
  var central = null, panel = null, syncing = false;
  function syncFrom(source) {
    if (syncing) return;
    syncing = true;
    try {
      var snap = source.snapshot();
      instances.forEach(function (inst) {
        if (inst === source) return;
        /* applyState never notifies: no sync echo loop. */
        inst.applyState(snap);
        if (inst.isVisible()) inst.refresh();
        else inst.markDirty(); });
    } finally { syncing = false; } }
  function wireCentral() {
    var root = document.getElementById("txn-chart-panel");
    var toggle = document.getElementById("txn-chart-toggle");
    if (!root) { central = null; return; }
    if (central && central.root === root) return;
    var prev = central ? central.snapshot() : null;
    central = create(root, {toggleBtn: toggle,
      onStateChange: syncFrom});
    instances = instances.filter(function (i) {
      return i !== panel && i.root.isConnected; });
    if (panel) instances.unshift(panel);
    instances.push(central);
    if (prev) {
      
      central.applyState(prev);
      central.setFilterSource(root);
      if (prev.open) central.open();
      else central.refresh(); }
  }
  var panelRoot = document.getElementById("panel-chart-panel");
  if (panelRoot) {
    panel = create(panelRoot, {onStateChange: syncFrom});
    instances.push(panel); }
  wireCentral();

  
  var debounce = null;
  function refreshVisible() {
    instances.forEach(function (inst) {
      if (inst.isVisible() || inst.isOpen()) inst.refresh();
      else inst.markDirty(); }); }
  document.addEventListener("change", function (ev) {
    if (!ev.target.classList || !ev.target.classList.contains("txn-select")) return;
    clearTimeout(debounce);
    debounce = setTimeout(refreshVisible, 150); });
  /* Selection restored after swap/reload/mode switch:
     chart subset scope follows the checked boxes. */
  document.addEventListener("aledger-selection-restored",
    function () {
      clearTimeout(debounce);
      debounce = setTimeout(refreshVisible, 150); });
  
  document.addEventListener("aledger:content", function () {
    var fresh = document.getElementById("txn-chart-panel");
    if (panel && fresh) {
      panel.setFilterSource(fresh);
      if (panel.isVisible()) panel.refresh(); }
    wireCentral(); });
  
  document.querySelectorAll('[data-detail-tab="chart"]').forEach(function (tab) {
      tab.addEventListener("click", function () {
        if (!panel) return;
        requestAnimationFrame(function () { panel.render();
          if (panel.isDirty()) panel.refresh(); }); }); });
  document.addEventListener("aledger:right-panel", function (ev) {
    if (!panel || !ev.detail || !ev.detail.scope) return;
    panel.setScope(ev.detail.scope);
    if (ev.detail.tab === "chart" || panel.isVisible())
      requestAnimationFrame(function () { panel.refresh(); }); });
  window.addEventListener("resize", function () {
    clearTimeout(debounce);
    debounce = setTimeout(function () {
      instances.forEach(function (inst) {
        if (inst.isVisible()) inst.render(); }); }, 150); });
  document.addEventListener("keydown", function (ev) {
    if (!central || ev.altKey || ev.ctrlKey || ev.metaKey) return;
    if (ev.key !== "c" && ev.key !== "C") return;
    var typing = window.hlKeys ? window.hlKeys.isTyping(ev.target)
      : /^(input|textarea|select)$/i.test(ev.target.tagName || "") || ev.target.isContentEditable;
    if (typing) return;
    var help = document.getElementById("help-overlay");
    var entry = document.getElementById("entry-panel");
    if ((help && help.classList.contains("open")) ||
        (entry && entry.classList.contains("open"))) return;
    ev.preventDefault();
    central.toggle(); });
  window.hlTxnChart = {
    create: create,
    register: function (inst) {
      if (instances.indexOf(inst) < 0) instances.push(inst); },
    unregister: function (inst) {
      instances = instances.filter(function (i) { return i !== inst; }); },
    syncFrom: syncFrom,
    central: function () { return central; },
    panel: function () { return panel; },
    open: function () { if (central) central.open(); },
    close: function () { if (central) central.close(); },
    toggle: function () { if (central) central.toggle(); },
    refresh: refreshVisible };
})();
