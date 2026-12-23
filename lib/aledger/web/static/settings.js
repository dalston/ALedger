/* Settings gear + panel mode. The gear (right of font -/+)
   toggles the right panel between its normal tabs
   (Details/Statistics/Transactions/Agent, state preserved
   untouched underneath) and Settings mode (only the old
   Settings tab's controls, in Appearance/General sub-tabs).
   On drawer widths (<=1100px) turning Settings on opens the
   drawer; turning it off closes the drawer again only if
   the gear opened it. Alt+, toggles too (keys.js predicate).
   Theme/background wiring stays in theme.js/app.js. */
(function () {
  "use strict";
  var gear = document.getElementById("settings-gear");
  var detail = document.getElementById("detail");
  var normal = document.getElementById("detail-normal");
  var settings = document.getElementById("detail-settings");
  if (!gear || !detail || !normal || !settings) return;
  var on = false, openedDrawer = false;
  var tabs = Array.prototype.slice.call(
    settings.querySelectorAll(".settings-tab"));

  function drawerOpen() {
    return document.body.classList.contains("detail-open");
  }
  function setDrawer(open) {
    var toggle = document.getElementById("detail-toggle");
    if (toggle && drawerOpen() !== open) toggle.click();
  }
  function activeTab() {
    return settings.querySelector(
      ".settings-tab.active") || tabs[0];
  }
  function setMode(next) {
    on = next;
    gear.setAttribute("aria-pressed", String(on));
    detail.setAttribute("data-panel-mode",
      on ? "settings" : "normal");
    normal.hidden = on;
    settings.hidden = !on;
    if (window.innerWidth <= 1100) {
      if (on && !drawerOpen()) {
        openedDrawer = true;
        setDrawer(true);
        var tab = activeTab();
        if (tab) tab.focus();
      } else if (!on && openedDrawer) {
        openedDrawer = false;
        setDrawer(false);
        gear.focus();
      }
    } else {
      openedDrawer = false;
    }
  }
  gear.addEventListener("click", function () {
    setMode(!on);
  });

  /* Sub-tabs: click, arrows/Home/End, roving tabindex;
     remembered for the session only. */
  function selectTab(tab, focus) {
    tabs.forEach(function (t) {
      var active = t === tab;
      t.classList.toggle("active", active);
      t.setAttribute("aria-selected", String(active));
      t.tabIndex = active ? 0 : -1;
    });
    var name = tab.getAttribute("data-settings-tab");
    settings.querySelectorAll("[data-settings-panel]")
      .forEach(function (panel) {
        panel.hidden = panel.getAttribute(
          "data-settings-panel") !== name;
      });
    try {
      sessionStorage.setItem("aledger-settings-tab", name);
    } catch (e) { /* private mode: page only */ }
    if (focus) tab.focus();
  }
  tabs.forEach(function (tab, i) {
    tab.addEventListener("click", function () {
      selectTab(tab, false);
    });
    tab.addEventListener("keydown", function (ev) {
      var j = null;
      if (ev.key === "ArrowRight") j = (i + 1) % tabs.length;
      else if (ev.key === "ArrowLeft")
        j = (i - 1 + tabs.length) % tabs.length;
      else if (ev.key === "Home") j = 0;
      else if (ev.key === "End") j = tabs.length - 1;
      if (j === null) return;
      ev.preventDefault();
      selectTab(tabs[j], true);
    });
  });
  try {
    var saved = sessionStorage.getItem(
      "aledger-settings-tab");
    tabs.forEach(function (tab) {
      if (tab.getAttribute("data-settings-tab") === saved)
        selectTab(tab, false);
    });
  } catch (e) { /* private mode: default tab */ }

  /* Alt+, toggles Settings mode; not over help/entry. */
  document.addEventListener("keydown", function (ev) {
    if (!window.hlKeys ||
        !window.hlKeys.isSettingsToggle(ev)) return;
    var help = document.getElementById("help-overlay");
    var entry = document.getElementById("entry-panel");
    if ((help && help.classList.contains("open")) ||
        (entry && entry.classList.contains("open"))) return;
    ev.preventDefault();
    setMode(!on);
  });

  window.hlSettings = {
    isOn: function () { return on; },
    toggle: function () { setMode(!on); },
    focusActiveTab: function () {
      var tab = activeTab();
      if (tab) tab.focus();
    }};
})();

/* Settings -> General: Ollama Test connection verdict. */
(function () {
  "use strict";
  var btn = document.getElementById("ollama-test");
  var out = document.getElementById("ollama-test-result");
  if (!btn || !out) return;
  btn.addEventListener("click", function () {
    out.textContent = "Testing Ollama connection…";
    var A = window.hlApp || {};
    var done = function (d) {
      out.textContent = d.message +
        (d.hint ? " Hint: " + d.hint : "") +
        (d.models && d.models.length ?
          " Models: " + d.models.join(", ") : "");
      if (window.hlToast) window.hlToast(out.textContent, d.code !== "ok");
    };
    if (A.api) {
      A.api("GET", "/api/ai/health").then(done).catch(function (e) {
        out.textContent = "AI unavailable: " + e.message +
          (e.hint ? " (" + e.hint + ")" : "");
      });
    } else {
      fetch("/api/ai/health").then(function (r) { return r.json(); })
        .then(done).catch(function (e) {
          out.textContent = "AI unavailable: " + e.message;
        });
    }
  });
})();
