/* ALedger parity app JS — vanilla, no CDN. DOM text via
   textContent/createElement for journal data (never as markup). */
(function () {
  "use strict";
  var org = document.body.getAttribute("data-organization") || "";
  var canWrite = document.body.getAttribute("data-can-write") === "1";
  var editMode = false;
  function $(id) { return document.getElementById(id); }
  function toast(msg, isError) {
    var el = $("toast");
    el.textContent = msg;
    el.className = "show" + (isError ? " error" : "");
    clearTimeout(el._t);
    el._t = setTimeout(function () { el.className = ""; }, 3200);
    var status = $("edit-status");
    if (status) status.textContent = msg;
  }
  window.hlToast = toast;
  function api(method, path, body) {
    var opts = {method: method,
      headers: {"Content-Type": "application/json"}};
    if (body !== undefined) opts.body = JSON.stringify(body);
    return fetch(path, opts).then(function (r) {
      return r.json().catch(function () { return {}; })
        .then(function (data) {
          if (!r.ok) throw new Error(data.error ||
            ("request failed: " + r.status));
          return data;
        });
    });
  }
  window.hlApi = api;
  window.hlOrg = function () { return org; };
  function mutate(method, path, body, done) {
    if (!canWrite) { toast("Read-only: viewer role", true); return; }
    toast("Working…");
    api(method, path, body).then(function (data) {
      toast("Saved.");
      if (done) done(data); else location.reload();
    }).catch(function (e) { toast(e.message, true); });
  }
  window.hlMutate = mutate;

  /* Theme cycle dark -> light -> slate (original order/icons) */
  var THEMES = ["dark", "light", "slate"];
  var ICONS = {dark: "☾", light: "☽", slate: "◑"};
  function applyTheme(theme) {
    THEMES.forEach(function (t) {
      document.documentElement.classList.remove(t);
    });
    if (theme !== "dark") document.documentElement.classList.add(theme);
    window.__hlTheme = theme;
    try {
      localStorage.setItem("hl-theme", theme);
      localStorage.setItem("aledger-theme", theme);
    } catch (e) {}
    var btn = $("theme-toggle");
    if (btn) btn.textContent = ICONS[theme] || ICONS.dark;
    var sel = $("cfg-theme");
    if (sel) sel.value = theme;
  }
  applyTheme(window.__hlTheme || "dark");
  $("theme-toggle").addEventListener("click", function () {
    var i = THEMES.indexOf(window.__hlTheme || "dark");
    applyTheme(THEMES[(i + 1) % THEMES.length]);
  });
  var cfgTheme = $("cfg-theme");
  if (cfgTheme) cfgTheme.addEventListener("change", function () {
    applyTheme(cfgTheme.value);
  });
  $("print-btn").addEventListener("click", function () {
    window.print();
  });
  var switcher = $("org-switcher");
  if (switcher) switcher.addEventListener("change", function () {
    var q = new URLSearchParams(location.search);
    q.set("organization", switcher.value);
    location.href = location.pathname + "?" + q.toString();
  });

  /* Edit mode toggle (original Read-Only / Editing button) */
  var editBtn = $("edit-mode-btn");
  function setEditMode(on) {
    editMode = on;
    document.body.classList.toggle("editing", on);
    if (editBtn) {
      editBtn.textContent = on ? "Editing" : "Read-Only";
      editBtn.classList.toggle("editing", on);
    }
    document.querySelectorAll(".txn-actions button, #bulk-apply")
      .forEach(function (b) { b.disabled = !on || !canWrite; });
  }
  if (editBtn) editBtn.addEventListener("click", function () {
    setEditMode(!editMode);
    toast(editMode ? "Edit mode on" : "Read-only");
  });
  setEditMode(false);

  /* Sidebar: filter, expand/collapse, lock */
  var acctSearch = $("acct-search");
  if (acctSearch) acctSearch.addEventListener("input", function () {
    var needle = acctSearch.value.toLowerCase();
    document.querySelectorAll(".acct-row").forEach(function (row) {
      row.style.display = row.getAttribute("data-account")
        .toLowerCase().includes(needle) ? "" : "none";
    });
  });
  function setTree(maxDepth) {
    document.querySelectorAll(".acct-row").forEach(function (row) {
      var depth = (parseInt(row.style.paddingLeft, 10) - 6) / 14;
      row.style.display = depth <= maxDepth ? "" : "none";
    });
  }
  var expandBtn = $("btn-expand-all");
  if (expandBtn) expandBtn.addEventListener("click", function () {
    setTree(99);
  });
  var collapseBtn = $("btn-collapse-one");
  if (collapseBtn) collapseBtn.addEventListener("click", function () {
    setTree(0);
  });
  var lockBtn = $("btn-tree-lock");
  if (lockBtn) lockBtn.addEventListener("click", function () {
    lockBtn.classList.toggle("active");
    toast(lockBtn.classList.contains("active") ?
      "Category tree locked" : "Category tree unlocked");
  });

  /* Detail tabs */
  document.querySelectorAll(".detail-tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      document.querySelectorAll(".detail-tab").forEach(function (t) {
        t.classList.toggle("active", t === tab);
      });
      var name = tab.getAttribute("data-detail-tab");
      document.querySelectorAll("[data-detail-panel]")
        .forEach(function (panel) {
          panel.hidden =
            panel.getAttribute("data-detail-panel") !== name;
        });
      if (window.innerWidth <= 1100) {
        $("detail").classList.add("mobile-open");
      }
    });
  });

  /* Period dropdown + zoom */
  var tpLabel = $("tp-label"), tpSelect = $("tp-period-select");
  if (tpLabel) tpLabel.addEventListener("click", function () {
    tpSelect.classList.toggle("open");
  });
  document.querySelectorAll("[data-period]").forEach(function (b) {
    b.addEventListener("click", function () {
      var q = new URLSearchParams(location.search);
      q.set("period", b.getAttribute("data-period"));
      q.delete("offset"); q.delete("begin"); q.delete("end");
      location.href = location.pathname + "?" + q.toString();
    });
  });
  function shiftPeriod(dir) {
    var q = new URLSearchParams(location.search);
    q.set("offset", String(
      parseInt(q.get("offset") || "0", 10) + dir));
    location.href = location.pathname + "?" + q.toString();
  }
  function zoomPeriod(dir) {
    var periods = ["day", "week", "month", "quarter", "year", "all"];
    var q = new URLSearchParams(location.search);
    var i = periods.indexOf(q.get("period") || "month");
    i = Math.max(0, Math.min(periods.length - 1, i + dir));
    q.set("period", periods[i]); q.delete("offset");
    location.href = location.pathname + "?" + q.toString();
  }
  window.hlApp = {api: api, mutate: mutate, toast: toast, org: org,
    canWrite: canWrite, editMode: function () { return editMode; },
    shiftPeriod: shiftPeriod, zoomPeriod: zoomPeriod};
})();
