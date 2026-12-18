/* ALedger chart-element + widget routing to the right panel.
   Chart elements (a.chart-link / a.drill-link: dashboard
   bars/legend, Top Accounts/Payees, budget progress,
   Transactions chart bars/slices/legend) no longer navigate
   the centre panel: plain click / Enter / Space opens the
   right-panel Transactions tab scoped to that element
   (account/search + range from its real href, via
   window.openRightPanel in right-panel.js). The href stays
   real, so middle-click opens the scoped Transactions page
   in a new tab natively, and with no right panel the click
   falls back to that href. Shift/Ctrl/Cmd-click accumulates
   elements (toggle, visible .chart-selected); releasing the
   last modifier opens the right-panel list for the union
   (accounts union, range widened to the union — one scope
   carries one range). Esc cancels accumulation; blur /
   tab-hidden cancels silently (never surprise-open).
   Widget background: clicking a dashboard widget's
   background (not a link/button/input inside it) selects it
   (.selected + aria-pressed) and shows its whole-widget
   transactions in whichever of Chart/Transactions is open,
   Chart when neither is (right-panel.js chooseTab). Inner
   interactive elements keep their behaviour; clicking
   another widget switches; Esc or empty centre background
   deselects. Tap = click. DOM text via textContent only. */
(function () {
  "use strict";
  /* Shared account drill-down builder (Rules rows; mirrors
     web.links): organization + period/offset/begin/end/month
     preserved, search/sort/file/prior account dropped. */
  window.hlAccountLink = window.hlCategoryLink = function (account, text, cls, org) {
    var cur = new URLSearchParams(location.search);
    var q = new URLSearchParams();
    q.set("organization", org || cur.get("organization") || "");
    ["period", "offset", "begin", "end", "month"].forEach(
      function (k) { if (cur.has(k)) q.set(k, cur.get(k)); });
    q.append("account", account);
    var a = document.createElement("a");
    a.className = cls || "account-link";
    a.textContent = text;
    a.href = "/transactions?" + q.toString();
    a.title = "View transactions for " + account +
      " in the current range";
    a.setAttribute("aria-label", a.title);
    return a;
  };
  /* No early return: chart panel renders elements after
     load; every handler below is delegated. */

  var selected = new Map(); /* accumulate key -> element */
  var held = new Set(); /* "shift" | "control" | "meta" */
  var pending = false; /* modifier-clicked, awaiting release */
  var status = document.createElement("div");
  status.className = "visually-hidden";
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  document.body.appendChild(status);
  var LINK = "a.chart-link, a.drill-link";

  function labelOf(el) {
    var label = el.getAttribute("data-label") ||
      el.getAttribute("data-account") || "";
    if (label) return label;
    var aria = el.getAttribute("aria-label") || "";
    var m = aria.match(/^View transactions for (.+?)(?:,|$)/);
    if (m) return m[1];
    m = aria.match(/^(.+?): .*— view transactions$/);
    if (m) return m[1];
    return (el.textContent || "").trim().slice(0, 80) ||
      "Chart selection";
  }
  function scopeOf(el) {
    var pure = window.hlRightPanelPure;
    var scope = pure
      ? pure.scopeFromHref(el.href, labelOf(el), location.href)
      : {label: labelOf(el), href: el.href, accounts: []};
    scope.source = "chart-element";
    /* Transactions chart of a filtered/selected set: keep
       the centre search/uncategorized + checkbox subset so
       the element list is the element's slice of THAT set,
       not of the whole journal. */
    if (el.closest && el.closest("#txn-chart-panel")) {
      var cur = new URLSearchParams(location.search);
      if (!scope.search && cur.get("search"))
        scope.search = cur.get("search");
      if (cur.get("uncategorized") === "1")
        scope.uncategorized = true;
      var boxes = document.querySelectorAll(
        ".txn-select:checked");
      if (boxes.length)
        scope.indices = Array.prototype.map.call(
          boxes, function (b) { return b.value; });
    }
    return scope;
  }
  function openTransactions(scope) {
    if (window.openRightPanel) {
      window.openRightPanel("transactions", scope);
    } else if (scope.href) {
      location.href = scope.href; /* no panel: old route */
    }
  }
  function keyOf(el) {
    return [el.getAttribute("data-account") || "",
            el.getAttribute("data-begin") || "",
            el.getAttribute("data-end") || "",
            el.getAttribute("href") || ""].join("|");
  }
  function announce() {
    var n = selected.size;
    status.textContent = n
      ? n + (n === 1 ? " element" : " elements") +
        " selected — release Shift/Ctrl to view transactions " +
        "in the right panel, Esc to cancel"
      : "";
  }
  function clear() {
    selected.forEach(function (el) {
      el.classList.remove("chart-selected");
    });
    selected.clear();
    pending = false;
    announce();
  }
  function toggle(el) {
    var key = keyOf(el);
    if (selected.has(key)) {
      selected.delete(key);
      el.classList.remove("chart-selected");
    } else {
      selected.set(key, el);
      el.classList.add("chart-selected");
    }
    pending = true;
    announce();
  }
  function escapeRe(text) {
    return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }
  function accumulatedScope() {
    var els = Array.from(selected.values());
    var scope = scopeOf(els[0]);
    var accounts = [], searches = [], labels = [];
    var begin = null, end = null;
    els.forEach(function (el) {
      var s = scopeOf(el);
      labels.push(s.label);
      s.accounts.forEach(function (a) {
        if (accounts.indexOf(a) < 0) accounts.push(a);
      });
      if (s.search && searches.indexOf(s.search) < 0)
        searches.push(s.search);
      var b = el.getAttribute("data-begin") || s.begin;
      var e = el.getAttribute("data-end") || s.end;
      if (b && (!begin || b < begin)) begin = b;
      if (e && (!end || e > end)) end = e;
    });
    scope.accounts = accounts;
    scope.label = labels.join(" + ");
    if (begin) scope.begin = begin;
    if (end) scope.end = end;
    if (begin || end) scope.month = "";
    /* Several payee searches union as one anchored regex;
       a single search (or none) rides verbatim. */
    if (searches.length > 1)
      scope.search = "/^(?:" +
        searches.map(escapeRe).join("|") + ")$/";
    else if (searches.length === 1)
      scope.search = searches[0];
    var q = new URLSearchParams();
    q.set("organization", scope.organization || "");
    q.set("period", scope.period || "month");
    if (scope.offset) q.set("offset", scope.offset);
    if (scope.begin) q.set("begin", scope.begin);
    if (scope.end) q.set("end", scope.end);
    if (!scope.begin && !scope.end && scope.month)
      q.set("month", scope.month);
    if (scope.search) q.set("search", scope.search);
    accounts.forEach(function (a) { q.append("account", a); });
    scope.href = "/transactions?" + q.toString();
    return scope;
  }
  function releaseAccumulated() {
    if (!selected.size) { pending = false; return; }
    var scope = accumulatedScope();
    clear();
    openTransactions(scope);
  }
  function modifierOf(ev) {
    if (ev.key === "Shift") return "shift";
    if (ev.key === "Control") return "control";
    if (ev.key === "Meta") return "meta";
    return null;
  }
  function anyHeld(ev) {
    return held.size > 0 || ev.shiftKey || ev.ctrlKey ||
      ev.metaKey;
  }

  document.addEventListener("click", function (ev) {
    if (ev.button !== 0 || ev.altKey) return;
    var el = ev.target.closest && ev.target.closest(LINK);
    if (el) {
      ev.preventDefault();
      if (ev.shiftKey || ev.ctrlKey || ev.metaKey) {
        if (ev.shiftKey) held.add("shift");
        if (ev.ctrlKey) held.add("control");
        if (ev.metaKey) held.add("meta");
        toggle(el);
      } else {
        clear();
        openTransactions(scopeOf(el));
      }
      return;
    }
  }, true);

  document.addEventListener("keydown", function (ev) {
    var mod = modifierOf(ev);
    if (mod) { held.add(mod); return; }
    if (ev.key === "Escape" && (pending || selected.size)) {
      ev.preventDefault();
      ev.stopPropagation();
      clear();
      return;
    }
    if (ev.key !== " " && ev.key !== "Enter") return;
    if (ev.altKey) return;
    var el = ev.target.closest && ev.target.closest(LINK);
    if (el && ev.key === " ") {
      /* Enter fires click natively; Space must not scroll. */
      ev.preventDefault();
      if (ev.shiftKey || ev.ctrlKey || ev.metaKey) {
        if (ev.shiftKey) held.add("shift");
        if (ev.ctrlKey) held.add("control");
        if (ev.metaKey) held.add("meta");
        toggle(el);
      } else {
        clear();
        openTransactions(scopeOf(el));
      }
      return;
    }
  }, true);

  document.addEventListener("keyup", function (ev) {
    var mod = modifierOf(ev);
    if (!mod) return;
    held.delete(mod);
    if (!pending) return; /* empty release: no-op */
    if (anyHeld(ev)) return; /* another modifier still down */
    releaseAccumulated();
  }, true);

  /* Modifier released outside the window (or tab hidden):
     cancel silently rather than opening on return. */
  window.addEventListener("blur", function () {
    held.clear();
    if (pending || selected.size) clear();
  });
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      held.clear();
      if (pending || selected.size) clear();
    }
  });
  window.hlChartRouting = {scopeOf: scopeOf,
    clearAccumulated: clear,
    accumulating: function () {
      return pending || selected.size > 0; }};
})();
