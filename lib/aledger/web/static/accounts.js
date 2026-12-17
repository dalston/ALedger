/* ALedger Accounts picker — multi-select account filter.
   Selection in URL as repeatable ?account= params. Plain
   click selects only that account; Shift+click / Space /
   Enter toggle; Shift+Enter / middle-click new tab. Up/Down
   move highlight (wrap). Plain `a` / Alt+[ focus Accounts
   (drawer on phone) when not typing; inside, `a` types into
   Filter accounts (full search language, $ = balance).
   Alt+Shift+A clears filters except date range. DOM text
   only via textContent. */
(function () {
  "use strict";
  var list = document.getElementById("account-list");
  var input = document.getElementById("acct-search");
  if (!list || !input) return;
  var FOCUS_KEY = "aledger-accounts-focus";

  function rows() {
    return Array.prototype.slice.call(
      list.querySelectorAll(".acct-row"));
  }
  function visibleRows() {
    return rows().filter(function (r) {
      return r.style.display !== "none";
    });
  }
  function accountOf(row) {
    return row ? row.getAttribute("data-account") || "" : "";
  }
  function selected() {
    return rows().filter(function (r) {
      return r.getAttribute("aria-selected") === "true" &&
        accountOf(r) !== "";
    }).map(accountOf);
  }
  function highlighted() {
    return list.querySelector(".acct-row.highlighted");
  }
  function setHighlight(row, scroll) {
    rows().forEach(function (r) {
      r.classList.toggle("highlighted", r === row);
    });
    if (row) {
      input.setAttribute("aria-activedescendant", row.id);
      if (scroll) row.scrollIntoView({block: "nearest"});
    } else {
      input.removeAttribute("aria-activedescendant");
    }
  }
  function fixHighlight() {
    var vis = visibleRows();
    var empty = document.getElementById("acct-empty");
    if (empty) empty.hidden = vis.length > 0;
    if (!vis.length) { setHighlight(null, false); return; }
    if (vis.indexOf(highlighted()) === -1) {
      setHighlight(vis[0], false);
    }
  }
  function moveHighlight(delta) {
    var vis = visibleRows();
    if (!vis.length) return;
    var i = vis.indexOf(highlighted());
    i = i === -1 ? 0 : (i + delta + vis.length) % vis.length;
    setHighlight(vis[i], true);
  }

  /* URL state: replace account= params, keep everything else
     (period/date range/search/sort), reset pagination. */
  function urlFor(accounts, clearAll) {
    var url = new URL(location.href);
    url.searchParams.delete("account");
    url.searchParams.delete("page");
    if (clearAll) {
      url.searchParams.delete("search");
      url.searchParams.delete("sort");
      url.searchParams.delete("uncategorized");
    }
    accounts.forEach(function (a) {
      url.searchParams.append("account", a);
    });
    url.hash = "";
    return url.pathname + "?" + url.searchParams.toString();
  }
  function go(accounts, restoreFocus) {
    if (restoreFocus) {
      try {
        sessionStorage.setItem(FOCUS_KEY,
          accountOf(highlighted()));
      } catch (e) { /* storage unavailable: plain reload */ }
    }
    location.href = urlFor(accounts, false);
  }
  function toggle(account, restoreFocus) {
    if (!account) { go([], restoreFocus); return; }
    var next = selected();
    var i = next.indexOf(account);
    if (i === -1) next.push(account); else next.splice(i, 1);
    go(next, restoreFocus);
  }
  function openNewTab(fallbackAccount) {
    var sel = selected();
    var accounts = sel.length ? sel
      : (fallbackAccount ? [fallbackAccount] : []);
    window.open(urlFor(accounts, false), "_blank", "noopener");
  }

  /* Filter-as-you-type: same query language as global search
     (fuzzy, "phrase", /regex/, -exclude, $balance); invalid
     regex/amount marks field, keeps last valid filtering. */
  var lastAcctTerms = [];
  input.addEventListener("input", function () {
    var terms;
    try { terms = window.hlSearch.compileQuery(input.value);
      input.removeAttribute("aria-invalid");
      input.title = "Fuzzy · \"phrase\" · /regex/ · -exclude · $balance";
    } catch (err) { input.setAttribute("aria-invalid", "true");
      input.title = err.message; terms = lastAcctTerms; }
    lastAcctTerms = terms;
    rows().forEach(function (row) {
      var amounts = (row.getAttribute("data-amounts") || "")
        .split(",").filter(Boolean).map(function (p) {
          var at = p.lastIndexOf(":");
          return [p.slice(0, at), p.slice(at + 1)]; });
      var bal = row.querySelector(".bal");
      row.style.display = window.hlSearch.textMatches(terms,
        [accountOf(row) || "all transactions",
         bal ? bal.textContent : ""], amounts) ? "" : "none";
    });
    var empty = document.getElementById("acct-empty");
    if (empty) empty.hidden = visibleRows().length > 1;
    fixHighlight();
  });
  /* Expand/collapse (app.js) also toggles row display. */
  ["btn-expand-all", "btn-collapse-one"].forEach(function (id) {
    var btn = document.getElementById(id);
    if (btn) btn.addEventListener("click", fixHighlight);
  });

  /* Mouse: plain click follows the href (select only this /
     All clears). Shift+click toggles. Middle-click opens the
     selection (or the clicked account) in a new tab. */
  list.addEventListener("click", function (ev) {
    var row = ev.target.closest(".acct-row");
    if (!row || !ev.shiftKey) return;
    ev.preventDefault();
    setHighlight(row, false);
    toggle(accountOf(row), false);
  });
  list.addEventListener("mousedown", function (ev) {
    if (ev.button === 1 && ev.target.closest(".acct-row")) {
      ev.preventDefault(); /* no autoscroll */
    }
  });
  list.addEventListener("auxclick", function (ev) {
    var row = ev.target.closest(".acct-row");
    if (!row || ev.button !== 1) return;
    ev.preventDefault();
    setHighlight(row, false);
    openNewTab(accountOf(row));
  });

  function openDrawer() {
    if (window.innerWidth > 900) return;
    if (window.hlShell && window.hlShell.openAccounts) {
      window.hlShell.openAccounts();
      return;
    }
    document.body.classList.add("accounts-open");
    var sidebar = document.getElementById("sidebar");
    if (sidebar) sidebar.classList.add("mobile-open");
    var backdrop = document.getElementById("drawer-backdrop");
    if (backdrop) backdrop.hidden = false;
    var toggleBtn = document.getElementById("accounts-toggle");
    if (toggleBtn) {
      toggleBtn.setAttribute("aria-expanded", "true");
    }
  }
  function focusPicker() {
    openDrawer();
    input.focus();
    input.select();
  }

  function isTyping(el) {
    if (!el) return false;
    var tag = (el.tagName || "").toLowerCase();
    return tag === "input" || tag === "textarea" ||
      tag === "select" || el.isContentEditable;
  }
  function overlayOpen() {
    var help = document.getElementById("help-overlay");
    var entry = document.getElementById("entry-panel");
    return (help && help.classList.contains("open")) ||
      (entry && entry.classList.contains("open"));
  }

  /* Capture phase so picker arrows/Space/Enter win over the
     transaction cursor (interact.js) inside the sidebar. */
  document.addEventListener("keydown", function (ev) {
    if (ev.defaultPrevented || ev.ctrlKey || ev.metaKey) return;
    /* Alt+Shift+A: clear all filters except date range
       (keys.js predicate; ev.code so macOS Option+Shift+A
       still matches). Plain Alt+A / Shift+A do not clear.
       Any other Alt+key, and Ctrl/Cmd+A above, never focus. */
    if (ev.altKey) {
      if (window.hlKeys && window.hlKeys.isClearFilters(ev) &&
          !isTyping(ev.target) && !overlayOpen()) {
        ev.preventDefault();
        var q0 = new URLSearchParams(location.search);
        if (!q0.has("account") && !q0.has("search") &&
            !q0.has("sort") && !q0.has("page") &&
            !q0.has("uncategorized")) {
          if (window.hlToast) window.hlToast("No filters to clear");
        } else {
          location.href = urlFor([], true);
        }
      }
      return;
    }
    var inPicker = ev.target === input ||
      (ev.target.closest &&
       ev.target.closest("#account-list") &&
       ev.target.closest(".acct-row"));
    if (inPicker && !ev.shiftKey &&
        (ev.key === "ArrowDown" || ev.key === "ArrowUp")) {
      ev.preventDefault(); ev.stopPropagation();
      moveHighlight(ev.key === "ArrowDown" ? 1 : -1);
      return;
    }
    if (inPicker && ev.key === "Enter" && ev.shiftKey) {
      ev.preventDefault(); ev.stopPropagation();
      openNewTab(accountOf(highlighted()));
      return;
    }
    if (inPicker && !ev.shiftKey &&
        (ev.key === "Enter" || ev.key === " ")) {
      ev.preventDefault(); ev.stopPropagation();
      var row = highlighted();
      if (row) toggle(accountOf(row), true);
      return;
    }
    if (isTyping(ev.target) || overlayOpen()) return;
    if (ev.shiftKey) return;
    /* Plain "a" focuses Accounts — but inside the Accounts
       panel it must type into Filter accounts (the input case
       is already returned above; rows/buttons in the panel
       also keep the key). Plain "c" no longer focuses. */
    var inAccounts = ev.target.closest &&
      ev.target.closest("#sidebar");
    if (ev.key === "a" && !inAccounts) {
      ev.preventDefault();
      focusPicker();
    }
  }, true);

  /* The period date form (shell) carries only organization +
     begin/end; add the filter state so Go preserves it. */
  var dateForm = document.querySelector(".tp-date-group");
  if (dateForm) {
    dateForm.addEventListener("submit", function () {
      var q = new URLSearchParams(location.search);
      ["period", "month", "search", "sort"].forEach(
        function (key) {
          if (q.has(key)) addHidden(key, q.get(key));
        });
      q.getAll("account").forEach(function (a) {
        addHidden("account", a);
      });
    });
    function addHidden(name, value) {
      var field = document.createElement("input");
      field.type = "hidden";
      field.name = name;
      field.value = value;
      dateForm.appendChild(field);
    }
  }

  /* After a keyboard toggle reload, return focus + highlight
     to the picker so Space/Enter can keep toggling. */
  var restore = null;
  try {
    restore = sessionStorage.getItem(FOCUS_KEY);
    if (restore !== null) sessionStorage.removeItem(FOCUS_KEY);
  } catch (e) { restore = null; }
  if (restore !== null) {
    var target = rows().filter(function (r) {
      return accountOf(r) === restore;
    })[0];
    if (target) setHighlight(target, true);
    focusPicker();
    input.setSelectionRange(input.value.length,
                            input.value.length);
  } else {
    fixHighlight();
  }
})();
