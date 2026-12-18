/* ALedger chart-element links — accumulate-then-release.
   Chart elements (bars/legend/progress, a.chart-link) are real
   links to Transactions for that account + range: plain click,
   Enter, and middle-click behave natively (middle = new tab).
   Shift+click or Ctrl+click (Cmd on macOS) instead toggles the
   element in a multi-selection without navigating; releasing
   the last held modifier navigates once to Transactions with
   every accumulated account as a repeatable account= param.
   Range: the elements' shared current range, except elements
   carrying data-begin/data-end (monthly bars, budget month)
   widen it to the union of their explicit ranges (one URL can
   carry only one range). Esc cancels; releasing with an empty
   selection is a no-op. If the modifier is released before the
   click lands, the click is a plain click and navigates at
   once. Keyup outside the window: blur clears the selection
   without navigating (never surprise-navigate on refocus).
   Accounts picker rows are not chart links and are untouched.
   DOM text is only ever set via textContent. */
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
  /* No early return: chart panel renders a.chart-link
     elements after load; handlers below are delegated. */

  var selected = new Map(); /* key -> element */
  var held = new Set(); /* "shift" | "control" | "meta" */
  var pending = false; /* modifier-clicked, awaiting release */
  var navigating = false;

  var status = document.createElement("div");
  status.className = "visually-hidden";
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  document.body.appendChild(status);

  function keyOf(el) {
    return [el.getAttribute("data-account") || "",
            el.getAttribute("data-begin") || "",
            el.getAttribute("data-end") || "",
            el.getAttribute("href") || ""].join("|");
  }
  function announce() {
    var n = selected.size;
    status.textContent = n
      ? n + (n === 1 ? " account" : " accounts") +
        " selected — release Shift/Ctrl to view transactions, " +
        "Esc to cancel"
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
  function navigate() {
    if (navigating || !selected.size) { pending = false; return; }
    var els = Array.from(selected.values());
    var url = new URL(els[0].href, location.href);
    var accounts = [];
    var begin = null, end = null;
    els.forEach(function (el) {
      var account = el.getAttribute("data-account");
      if (account && accounts.indexOf(account) === -1) {
        accounts.push(account);
      }
      var b = el.getAttribute("data-begin");
      var e = el.getAttribute("data-end");
      if (b && (!begin || b < begin)) begin = b;
      if (e && (!end || e > end)) end = e;
    });
    url.searchParams.delete("account");
    url.searchParams.delete("page");
    accounts.forEach(function (a) {
      url.searchParams.append("account", a);
    });
    if (begin) url.searchParams.set("begin", begin);
    if (end) url.searchParams.set("end", end);
    if (begin || end) url.searchParams.delete("month");
    url.hash = "";
    navigating = true;
    clear();
    location.href = url.pathname + "?" + url.searchParams.toString();
    /* If the navigation is cancelled (e.g. beforeunload),
       do not stay wedged: a later accumulate can retry. */
    setTimeout(function () { navigating = false; }, 0);
  }
  function modifierOf(ev) {
    if (ev.key === "Shift") return "shift";
    if (ev.key === "Control") return "control";
    if (ev.key === "Meta") return "meta";
    return null;
  }
  function anyHeld(ev) {
    return held.size > 0 || ev.shiftKey || ev.ctrlKey || ev.metaKey;
  }

  document.addEventListener("click", function (ev) {
    if (ev.button !== 0 || ev.altKey) return;
    var el = ev.target.closest && ev.target.closest("a.chart-link");
    if (!el) return;
    if (!(ev.shiftKey || ev.ctrlKey || ev.metaKey)) {
      clear(); /* plain click / Enter: native navigation */
      return;
    }
    ev.preventDefault();
    if (ev.shiftKey) held.add("shift");
    if (ev.ctrlKey) held.add("control");
    if (ev.metaKey) held.add("meta");
    toggle(el);
  }, true);

  document.addEventListener("keydown", function (ev) {
    var mod = modifierOf(ev);
    if (mod) { held.add(mod); return; }
    if (ev.key === "Escape" && (pending || selected.size)) {
      ev.preventDefault();
      ev.stopPropagation();
      clear();
    }
  }, true);

  document.addEventListener("keyup", function (ev) {
    var mod = modifierOf(ev);
    if (!mod) return;
    held.delete(mod);
    if (!pending) return; /* empty release: no-op */
    if (anyHeld(ev)) return; /* another modifier still down */
    if (!selected.size) { pending = false; return; }
    navigate();
  }, true);

  /* Modifier released outside the window (or tab hidden):
     cancel silently rather than navigating on return. */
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
})();
