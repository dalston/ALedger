(function () {
  "use strict";
  var org = document.body.getAttribute("data-organization") || "";
  var canWrite = document.body.getAttribute("data-can-write") === "1";
  var editMode = false;
  function $(id) { return document.getElementById(id); }
  function toast(msg, isError, opts) {
    /* Passive timed status-bar message (status-bar.js);
       fallback before it loads: edit-status text only. */
    if (window.hlStatus) { window.hlStatus(msg, isError, opts); return; }
    var status = $("edit-status");
    if (status) status.textContent = msg; }
  window.hlToast = toast;
  function api(method, path, body) {
    if (method === "POST" && window.hlAiActivity &&
        /^\/api\/(ai\/(suggest|auto-assign)|rules\/ai-suggest|agent)$/
          .test(path.split("?")[0]) &&
        !(body && body.async)) /* job registers itself */
      return hlAiActivity.api(path, body, "AI operation");
    var opts = {method: method,
      headers: {"Content-Type": "application/json"}};
    if (body !== undefined) opts.body = JSON.stringify(body);
    return fetch(path, opts).then(function (r) {
      return r.json().catch(function () { return {}; })
        .then(function (data) {
          if (!r.ok) { var e = new Error((data.message || data.error) ||
            ("request failed: " + r.status));
            e.code = data.code; e.hint = data.hint; throw e; }
          return data; }); }); }
  window.hlApi = api;
  window.hlOrg = function () { return org; };
  function mutate(method, path, body, done) {
    if (!canWrite) { toast("Read-only: viewer role", true); return; }
    toast("Working…");
    api(method, path, body).then(function (data) {
      toast("Saved.");
      if (done) done(data); else location.reload();
    }).catch(function (e) { toast(e.message, true); }); }
  window.hlMutate = mutate;
  var THEMES = ["dark", "light", "forest"];
  var ICONS = {dark: "☾", light: "☽", forest: "🌲"};
  function applyTheme(theme) {
    if (THEMES.indexOf(theme) < 0) theme = "dark";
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
    if (btn) { btn.textContent = ICONS[theme];
      btn.title = "Cycle color theme (current: " + theme + ")"; }
    var sel = $("cfg-theme");
    if (sel) sel.value = theme;
  }
  applyTheme(window.__hlTheme || "dark");
  $("theme-toggle").addEventListener("click", function () {
    var i = THEMES.indexOf(window.__hlTheme || "dark");
    applyTheme(THEMES[(i + 1) % THEMES.length]);
  });
  var cfgTheme = $("cfg-theme");
  if (cfgTheme) cfgTheme.addEventListener("change",
    function () { applyTheme(cfgTheme.value); });
  $("print-btn").addEventListener("click",
    function () { window.print(); });
  /* Edit mode: button + Shift+E (keys.js); session-persisted
     so reloads/search swaps keep it; selection untouched. */
  var editBtn = $("edit-mode-btn");
  function setEditMode(on) {
    editMode = !!on && canWrite; on = editMode;
    try { sessionStorage.setItem("aledger-edit-mode",
      on ? "1" : "0"); } catch (e) {}
    document.body.classList.toggle("editing", on);
    if (editBtn) {
      editBtn.textContent = on ? "Editing" : "Read-Only";
      editBtn.classList.toggle("editing", on);
      editBtn.setAttribute("aria-pressed", String(on));
      editBtn.title = "Toggle Editing mode (Shift+E)"; }
    document.querySelectorAll(".txn-actions button:not([data-action=note]), #bulk-apply, .bulk-field")
      .forEach(function (b) { b.disabled = !on || !canWrite; });
    document.dispatchEvent(new CustomEvent(
      "aledger-edit-mode", {detail: {editing: on}}));
  }
  function toggleEditMode() {
    if (!canWrite) { toast("Read-only: viewer role", true); return; }
    setEditMode(!editMode);
    toast(editMode ? "Edit mode on" : "Read-only"); }
  if (editBtn) editBtn.addEventListener("click", toggleEditMode);
  if (window.hlKeys) window.hlKeys.wireEditModeToggle(toggleEditMode);
  var savedEdit = false;
  try { savedEdit = sessionStorage.getItem(
    "aledger-edit-mode") === "1"; } catch (e) {}
  setEditMode(savedEdit);
  document.addEventListener("aledger:content",
    function () { setEditMode(editMode); });
  function setTree(maxDepth) {
    document.querySelectorAll(".acct-row").forEach(function (row) {
      var depth = (parseInt(row.style.paddingLeft, 10) - 6) / 14;
      row.style.display = depth <= maxDepth ? "" : "none"; }); }
  var expandBtn = $("btn-expand-all");
  if (expandBtn) expandBtn.addEventListener("click",
    function () { setTree(99); });
  var collapseBtn = $("btn-collapse-one");
  if (collapseBtn) collapseBtn.addEventListener("click",
    function () { setTree(0); });
  var lockBtn = $("btn-tree-lock");
  if (lockBtn) lockBtn.addEventListener("click", function () {
    lockBtn.classList.toggle("active");
    toast(lockBtn.classList.contains("active") ?
      "Account tree locked" : "Account tree unlocked");
  });
  /* Detail tabs */
  document.querySelectorAll(".detail-tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      document.querySelectorAll(".detail-tab").forEach(function (t) {
        t.classList.toggle("active", t === tab); });
      var name = tab.getAttribute("data-detail-tab");
      document.querySelectorAll("[data-detail-panel]")
        .forEach(function (panel) {
          panel.hidden =
            panel.getAttribute("data-detail-panel") !== name; });
      if (window.innerWidth <= 1100)
        $("detail").classList.add("mobile-open"); }); });
  /* Period dropdown + zoom */
  var tpLabel = $("tp-label"), tpSelect = $("tp-period-select");
  if (tpLabel) tpLabel.addEventListener("click", function () {
    tpSelect.classList.toggle("open"); });
  document.querySelectorAll("[data-period]").forEach(function (b) {
    b.addEventListener("click", function () {
      var q = new URLSearchParams(location.search);
      q.set("period", b.getAttribute("data-period"));
      q.delete("offset"); q.delete("begin"); q.delete("end"); q.delete("range");
      q.delete("month");
      location.href = location.pathname + "?" + q.toString();
    });
  });
  function shiftPeriod(dir) {
    var q = new URLSearchParams(location.search);
    q.set("offset", String(parseInt(q.get("offset") || "0", 10) + dir));
    q.delete("begin"); q.delete("end"); q.delete("range"); q.delete("month");
    location.href = location.pathname + "?" + q.toString(); }
  function zoomPeriod(dir) {
    var periods = ["day", "week", "month", "quarter", "year", "all"];
    var q = new URLSearchParams(location.search);
    var i = periods.indexOf(q.get("period") || "month");
    i = Math.max(0, Math.min(periods.length - 1, i + dir));
    q.set("period", periods[i]); q.delete("offset");
    q.delete("begin"); q.delete("end"); q.delete("range"); q.delete("month");
    location.href = location.pathname + "?" + q.toString(); }
  /* Responsive shell: nav + drawers (detail drawer <=1100px). */
  var PHONE = window.matchMedia("(max-width: 720px)");
  var backdrop = $("drawer-backdrop"), helpOpener = null;
  var PANELS = [
    {key: "nav", toggle: $("nav-toggle"), bodyClass: "nav-open",
     panel: $("primary-nav"),
     labels: ["Open navigation", "Close navigation"]},
    {key: "accounts", toggle: $("accounts-toggle"),
     bodyClass: "accounts-open", panel: $("sidebar")},
    {key: "detail", toggle: $("detail-toggle"),
     bodyClass: "detail-open", panel: $("detail")}];
  function isOpen(p) {
    return document.body.classList.contains(p.bodyClass); }
  function syncBackdrop() {
    if (backdrop) backdrop.hidden =
      !(PANELS.some(isOpen) && window.innerWidth <= 1100);
  }
  function setPanel(p, open, refocus) {
    document.body.classList.toggle(p.bodyClass, open);
    if (p.panel && p.key !== "nav")
      p.panel.classList.toggle("mobile-open", open);
    if (p.toggle) {
      p.toggle.setAttribute("aria-expanded", String(open));
      if (p.labels) p.toggle.setAttribute("aria-label",
        open ? p.labels[1] : p.labels[0]);
    }
    syncBackdrop();
    if (!open && refocus && p.toggle) p.toggle.focus();
  }
  function closePanels(except, refocus) {
    PANELS.forEach(function (p) {
      if (p !== except && isOpen(p)) setPanel(p, false, refocus);
    });
  }
  function togglePanel(p) {
    var open = !isOpen(p);
    if (open && PHONE.matches) closePanels(p, false);
    setPanel(p, open, false);
    if (!open) { if (p.toggle) p.toggle.focus(); return; }
    var target = p.key === "nav" ?
      document.querySelector("#primary-nav a") :
      (p.panel && p.panel.querySelector(".drawer-close"));
    if (target) target.focus();
  }
  PANELS.forEach(function (p) {
    if (p.toggle) p.toggle.addEventListener("click",
      function () { togglePanel(p); });
  });
  document.querySelectorAll(".drawer-close").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var host = btn.closest("#sidebar, #detail");
      PANELS.forEach(function (p) {
        if (host && p.panel === host) setPanel(p, false, true);
      });
    });
  });
  if (backdrop) backdrop.addEventListener("click",
    function () { closePanels(null, true); });
  document.querySelectorAll("#primary-nav a").forEach(function (a) {
    a.addEventListener("click",
      function () { setPanel(PANELS[0], false, false); }); });
  function onBreakpoint() {
    if (!PHONE.matches) closePanels(null, false);
    syncBackdrop(); }
  if (PHONE.addEventListener)
    PHONE.addEventListener("change", onBreakpoint);
  else if (PHONE.addListener) PHONE.addListener(onBreakpoint);
  window.addEventListener("resize", function () {
    if (window.innerWidth > 1100) closePanels(null, false);
    syncBackdrop();
  });
  /* Help dialog: open/close with focus return to the opener.
     Esc priority (closeTop): help, Quick Entry, nav/drawers. */
  function setHelp(open, opener) {
    var overlay = $("help-overlay");
    if (!overlay) return;
    if (open) helpOpener = opener || document.activeElement;
    overlay.classList.toggle("open", open);
    var btn = $("help-open");
    if (btn) btn.setAttribute("aria-expanded", String(open));
    var target = open ? $("help-close") : helpOpener;
    if (target && target.focus) target.focus();
  }
  var helpOpenBtn = $("help-open");
  if (helpOpenBtn) helpOpenBtn.addEventListener("click", function () {
    setHelp(!$("help-overlay").classList.contains("open"), helpOpenBtn); });
  var helpCloseBtn = $("help-close");
  if (helpCloseBtn) helpCloseBtn.addEventListener("click",
    function () { setHelp(false); });
  function closeTop() {
    var overlay = $("help-overlay"), entry = $("entry-panel");
    if (overlay && overlay.classList.contains("open")) {
      setHelp(false); return true;
    }
    if (entry && entry.classList.contains("open")) {
      entry.classList.remove("open");
      if ($("entry-open")) $("entry-open").focus();
      return true;
    }
    if (PANELS.some(isOpen)) { closePanels(null, true); return true; }
    return false;
  }
  /* Panel focus: Alt+[ Accounts, Alt+] detail, Alt+| main. */
  function focusAccounts() {
    if (!PANELS[1].panel) return;
    if (window.innerWidth <= 900 && !isOpen(PANELS[1]))
      togglePanel(PANELS[1]);
    var input = $("acct-search");
    if (input) { input.focus(); input.select(); }
  }
  function focusDetail() {
    if (!PANELS[2].panel) return;
    if (window.innerWidth <= 1100 && !isOpen(PANELS[2]))
      togglePanel(PANELS[2]);
    /* Respect panel mode: Settings sub-tab vs normal tab. */
    if (window.hlSettings && window.hlSettings.isOn()) {
      window.hlSettings.focusActiveTab(); return; }
    var tab = PANELS[2].panel.querySelector(
      "#detail-normal .detail-tab.active, .detail-tab");
    if (tab) tab.focus();
  }
  function focusMain() {
    closePanels(null, false);
    var row = document.querySelector(
      "#txn-table tbody tr.cursor, #rules-list .rules-row.cursor");
    if (row && row.tabIndex >= 0) row.focus();
    else if ($("content")) $("content").focus();
  }
  if (window.hlKeys) window.hlKeys.wirePanelFocus(
    {accounts: focusAccounts, detail: focusDetail,
     main: focusMain});
  window.hlShell = {closeTop: closeTop, setHelp: setHelp,
    focusAccounts: focusAccounts, focusDetail: focusDetail,
    focusMain: focusMain,
    openAccounts: function () {
      if (window.innerWidth <= 900 && !isOpen(PANELS[1]))
        togglePanel(PANELS[1]); },
    toggleHelp: function (opener) {
      var overlay = $("help-overlay");
      setHelp(!(overlay && overlay.classList.contains("open")),
        opener);
    }};
  window.hlApp = {api: api, mutate: mutate, toast: toast, org: org,
    canWrite: canWrite, editMode: function () { return editMode; },
    setEditMode: setEditMode,
    shiftPeriod: shiftPeriod, zoomPeriod: zoomPeriod};
})();
