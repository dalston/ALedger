/* ALedger dynamic search filtering (browser only; query
   language in search-core.js = window.hlSearch). Typing in
   #search-box debounces 150ms, fetches the same view
   server-filtered, swaps #content around the live search box
   (focus/caret preserved), history.replaceState updates URL.
   Invalid regex/amount: field marked, message shown, last
   valid results kept — never match-all, never crash. */
(function () {
  "use strict";
  var compileQuery = window.hlSearch.compileQuery;
  function init() {
    var box = document.getElementById("search-box");
    var content = document.getElementById("content");
    if (!box || !content) return;
    /* Assign owns its queue state in assign.js; a content
       swap would orphan it. Its search submits normally
       (GET reload) instead of dynamic swapping. */
    if (document.body.dataset.view === "assign") return;
    var form = box.closest("form");
    var timer = null, seq = 0, lastValid = box.value;
    try { compileQuery(box.value); } catch (e) { lastValid = ""; }

    function showError(msg) {
      var el = document.getElementById("search-error");
      if (el) { el.textContent = msg || ""; el.hidden = !msg; }
      if (msg) box.setAttribute("aria-invalid", "true");
      else box.removeAttribute("aria-invalid");
    }

    function apply(html, url) {
      /* Preserve scroll + Editing mode across the swap:
         live search must behave identically in Read-Only
         and Editing (app.js re-applies edit mode on
         aledger:content; body.editing class is untouched). */
      var scrollY = window.scrollY;
      var contentScroll = content.scrollTop;
      var doc = new DOMParser().parseFromString(html, "text/html");
      var fresh = doc.getElementById("content");
      if (!fresh) return;
      /* Swap everything except the live search form so focus
         and caret survive; refresh pills inside the form. */
      var freshForm = fresh.querySelector(".global-search-bar");
      /* The live form rides in the floating stack; preserve
         the whole stack node so focus/caret + sticky bar
         survive the swap untouched. */
      var keep = form && form.closest(".floating-stack") || form;
      var freshKeep = freshForm &&
        freshForm.closest(".floating-stack") || freshForm;
      Array.prototype.slice.call(content.children).forEach(
        function (node) {
          if (node !== keep) node.remove();
        });
      Array.prototype.slice.call(fresh.children).forEach(
        function (node) {
          if (freshKeep && node === freshKeep) return;
          content.appendChild(document.importNode(node, true));
        });
      if (freshForm && form) {
        var tags = form.querySelector(".filter-tags");
        var freshTags = freshForm.querySelector(".filter-tags");
        if (tags && freshTags) tags.innerHTML = freshTags.innerHTML;
        var reset = form.querySelector(".reset-filters-btn");
        var freshReset = freshForm.querySelector(".reset-filters-btn");
        if (reset && freshReset)
          reset.setAttribute("href", freshReset.getAttribute("href"));
      }
      /* Accounts-panel filtered totals live in the sidebar,
         outside #content: refresh each row's total/dim state
         from the fetched page so they track the filter live.
         (Transactions title total is inside #content and is
         swapped with it.) */
      doc.querySelectorAll(".acct-row[data-account]").forEach(
        function (freshRow) {
          var sel = '.acct-row[data-account="' +
            CSS.escape(freshRow.getAttribute("data-account")) +
            '"]';
          var row = document.querySelector(sel);
          if (!row) return;
          var bal = row.querySelector(".bal");
          var freshBal = freshRow.querySelector(".bal");
          if (bal && freshBal) bal.textContent =
            freshBal.textContent;
          row.setAttribute("data-amounts",
            freshRow.getAttribute("data-amounts") || "");
          row.classList.toggle("dim",
            freshRow.classList.contains("dim"));
        });
      /* Uncategorized badge lives in the period bar. */
      var badge = document.querySelector("#uncategorized-count");
      var freshBadge = doc.querySelector("#uncategorized-count");
      if (badge && freshBadge) {
        badge.textContent = freshBadge.textContent;
        badge.setAttribute("data-count",
          freshBadge.getAttribute("data-count"));
      }
      history.replaceState(null, "", url);
      document.dispatchEvent(new CustomEvent("aledger:content"));
      content.scrollTop = contentScroll;
      window.scrollTo(window.scrollX, scrollY);
    }

    function run() {
      var value = box.value;
      try { compileQuery(value); }
      catch (err) { showError(err.message); return; }
      showError("");
      lastValid = value;
      var url = new URL(location.href);
      if (value) url.searchParams.set("search", value);
      else url.searchParams.delete("search");
      url.searchParams.delete("page"); /* pagination reset */
      var mine = ++seq;
      box.setAttribute("aria-busy", "true");
      fetch(url.toString(), { headers: { "X-Requested-With": "fetch" } })
        .then(function (r) { return r.text(); })
        .then(function (html) {
          if (mine !== seq) return;
          box.removeAttribute("aria-busy");
          if (box.value === value) apply(html, url.toString());
        })
        .catch(function () {
          if (mine === seq) {
            box.removeAttribute("aria-busy");
            showError("search failed — connection problem");
          }
        });
    }

    /* Refresh the current view in place after a mutation
       (bulk edit): same swap as live search, so Editing mode,
       selection, highlight, scroll, sidebar totals, title
       total and chart scope all update without a reload.
       Resolves after the swap (aledger:content dispatched). */
    window.hlRefreshView = function () {
      var url = location.href;
      return fetch(url, {headers: {"X-Requested-With": "fetch"}})
        .then(function (r) { return r.text(); })
        .then(function (html) { apply(html, url); });
    };
    box.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(run, 150);
    });
    box.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && box.value) {
        ev.preventDefault();
        ev.stopPropagation();
        box.value = "";
        clearTimeout(timer);
        run();
      }
    });
    if (form) form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      clearTimeout(timer);
      run();
    });
  }
  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", init);
  else init();
})();
