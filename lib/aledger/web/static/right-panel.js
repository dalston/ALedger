/* ALedger right panel — shared scope routing API.
   One entry point every central chart/widget (and the
   parallel Chart-tab work) targets instead of navigating
   the centre panel:
     window.openRightPanel(tab, scope)
     window.hlRightPanel.open(tab, scope)
   tab: "transactions" | "chart" (aliases chart-txns /
   txn-chart accepted). scope: {label, accounts[], search,
   begin, end, period, offset, month, uncategorized, href,
   source, widget} — the Transactions-page query language.
   Behaviour: activates the tab through the existing shell
   tab wiring (drawer opens on narrow screens), records the
   scope, dispatches cancelable "aledger:right-panel"
   {tab, scope} so a Chart tab can render the same scope,
   and fills the Transactions list from
   GET /api/panel/transactions (server mini-row component;
   same filtering as the centre views). Graceful fallback:
   no Chart tab yet -> Transactions tab; no panel at all ->
   follow scope.href (old central navigation) so nothing
   is ever a dead click. Middle-click never reaches here:
   chart elements stay real links with real hrefs. */
(function () {
  "use strict";
  var TAB_ALIASES = {transactions: ["chart-txns", "transactions"],
    chart: ["chart", "txn-chart", "chart-panel"]};
  var state = {scope: null, seq: 0, tab: null};

  /* Pure helpers (node-tested): tab choice + scope params. */
  function canonicalTab(tab) {
    if (tab === "chart" || tab === "txn-chart" ||
        tab === "chart-panel") return "chart";
    return "transactions";
  }
  function chooseTab(requested, current, hasChart,
                     hasTransactions) {
    /* Widget rule: whichever of Chart/Transactions is open
       stays; neither open -> Chart (Transactions fallback
       when no Chart tab exists yet). Explicit requests
       (chart element -> transactions) always win. */
    if (requested) {
      var want = canonicalTab(requested);
      if (want === "chart" && !hasChart)
        return hasTransactions ? "transactions" : null;
      if (want === "transactions" && !hasTransactions)
        return hasChart ? "chart" : null;
      return want;
    }
    if (current === "chart" && hasChart) return "chart";
    if (current === "transactions" && hasTransactions)
      return "transactions";
    if (hasChart) return "chart";
    return hasTransactions ? "transactions" : null;
  }
  function scopeParams(scope, organization) {
    var q = new URLSearchParams();
    scope = scope || {};
    q.set("organization",
          scope.organization || organization || "");
    q.set("period", scope.period || "month");
    if (scope.period !== "all") {
      if (scope.offset) q.set("offset", String(scope.offset));
      if (scope.begin) q.set("begin", scope.begin);
      if (scope.end) q.set("end", scope.end);
      if (!scope.begin && !scope.end && scope.month)
        q.set("month", scope.month);
    }
    if (scope.search) q.set("search", scope.search);
    if (scope.range) q.set("range", scope.range);
    if (scope.uncategorized) q.set("uncategorized", "1");
    if (scope.indices && scope.indices.length)
      q.set("indices", scope.indices.join(","));
    (scope.accounts || []).forEach(function (a) {
      if (a) q.append("account", a);
    });
    (scope.rulePatterns || []).forEach(function (p) {
      if (p) q.append("rule_pattern", p);
    });
    return q;
  }
  function scopeFromHref(href, label, base) {
    /* Chart-element scope = its drill-down href, verbatim:
       account(s) + range (+ payee search) exactly as the
       old central navigation would have filtered. */
    var url = new URL(href, base || "http://localhost/");
    var q = url.searchParams;
    return {label: label || "", source: "chart-element",
      href: url.pathname + "?" + q.toString(),
      organization: q.get("organization") || "",
      period: q.get("period") || "month",
      offset: q.get("offset") || "",
      begin: q.get("begin") || "", end: q.get("end") || "",
      month: q.get("month") || "",
      search: q.get("search") || "",
      uncategorized: q.get("uncategorized") === "1",
      accounts: q.getAll("account")};
  }
  var pure = {canonicalTab: canonicalTab,
    chooseTab: chooseTab, scopeParams: scopeParams,
    scopeFromHref: scopeFromHref};
  if (typeof window !== "undefined")
    window.hlRightPanelPure = pure;
  if (typeof document === "undefined") return;

  function $(id) { return document.getElementById(id); }
  function tabButton(tab) {
    var names = TAB_ALIASES[tab] || [tab];
    for (var i = 0; i < names.length; i++) {
      var btn = document.querySelector(
        '[data-detail-tab="' + names[i] + '"]');
      if (btn) return btn;
    }
    return null;
  }
  function currentTab() {
    var active = document.querySelector(
      "#detail-normal .detail-tab.active");
    if (!active) return null;
    var name = active.getAttribute("data-detail-tab");
    if (TAB_ALIASES.chart.indexOf(name) >= 0) return "chart";
    if (TAB_ALIASES.transactions.indexOf(name) >= 0)
      return "transactions";
    return name;
  }
  function scopeLine(scope, data) {
    var label = (scope && scope.label) || "Transactions";
    if (!data) return label + " — loading…";
    var n = data.count;
    var line = label + " · " + n +
      (n === 1 ? " transaction" : " transactions");
    if (data.shown < n)
      line += " (showing first " + data.shown + ")";
    if (data.period_label) line += " · " + data.period_label;
    return line;
  }
  function renderScope(scope, data) {
    var head = $("panel-txns-head"), body = $("panel-txns-body");
    if (head) head.textContent = "Transactions — " +
      ((scope && scope.label) || "Scope");
    var line = $("panel-txns-scope");
    if (!line && body && body.parentNode) {
      line = document.createElement("p");
      line.id = "panel-txns-scope";
      line.className = "panel-scope";
      line.setAttribute("role", "status");
      line.setAttribute("aria-live", "polite");
      body.parentNode.insertBefore(line, body);
    }
    if (line) line.textContent = scopeLine(scope, data);
    if (body && data) {
      /* Server-escaped mini-row component HTML only
         (web.txn_actions.mini_txn_rows); journal text is
         escaped server-side, never interpolated here. */
      body.innerHTML = data.html || "";
      if (data.count === 0 && scope && scope.rulePatterns)
        body.innerHTML =
          '<div class="empty">No related transactions</div>';
      if (window.hlApp && !window.hlApp.editMode())
        body.querySelectorAll(".txn-actions button")
          .forEach(function (b) { b.disabled = true; });
    }
  }
  function fetchScope(scope) {
    var org = document.body.getAttribute(
      "data-organization") || "";
    var path = "/api/panel/transactions?" +
      scopeParams(scope, org).toString();
    var seq = ++state.seq;
    renderScope(scope, null);
    var done = function (data) {
      if (seq !== state.seq) return data; /* stale */
      renderScope(scope, data);
      document.dispatchEvent(new CustomEvent(
        "aledger:panel-transactions",
        {detail: {scope: scope, count: data.count,
                  shown: data.shown}}));
      return data;
    };
    var fail = function (err) {
      if (seq !== state.seq) return;
      var line = $("panel-txns-scope");
      if (line) line.textContent =
        ((scope && scope.label) || "Transactions") +
        " — could not load: " +
        ((err && err.message) || err);
      if (window.hlToast)
        window.hlToast("Could not load transactions", true);
    };
    if (window.hlApi)
      return window.hlApi("GET", path).then(done, fail);
    return fetch(path).then(function (r) {
      if (!r.ok) throw new Error("request failed: " + r.status);
      return r.json();
    }).then(done, fail);
  }
  function open(tab, scope) {
    var hasChart = !!tabButton("chart");
    var hasTxns = !!tabButton("transactions") ||
      !!$("panel-txns-body");
    var chosen = chooseTab(tab, currentTab(), hasChart,
                           hasTxns);
    if (!chosen) { /* no right panel: old navigation */
      if (scope && scope.href) location.href = scope.href;
      return Promise.resolve(null);
    }
    state.scope = scope || null;
    state.tab = chosen;
    var btn = tabButton(chosen);
    if (btn) btn.click(); /* shell wiring + drawer */
    /* Chart-tab slice renders from this event; canceling
       it claims rendering (list still fills below so the
       Transactions tab holds the same scope). */
    document.dispatchEvent(new CustomEvent(
      "aledger:right-panel",
      {detail: {tab: chosen, scope: scope},
       cancelable: true}));
    if (scope) return fetchScope(scope);
    return Promise.resolve(null);
  }
  window.openRightPanel = open;
  window.hlRightPanel = {
    open: open,
    openTransactions: function (scope) {
      return open("transactions", scope); },
    openChartOrTransactions: function (scope) {
      return open(null, scope); },
    currentTab: currentTab,
    hasTab: function (tab) {
      return !!tabButton(canonicalTab(tab)); },
    scope: function () { return state.scope; },
    pure: pure
  };
})();
