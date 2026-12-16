/* Theme + font-size init — blocking, before paint (no FOUC).
   Theme keys: hl-theme (dark|light|slate), aledger-theme
   fallback. Font size: aledger-font-size, integer px clamped
   to 14-22 (default 16, 1px steps) set as the root font size
   so every rem in the stylesheets scales with it. The
   period-bar +/- buttons (right of Read-Only) step and
   persist it; they are native buttons, so keyboard reachable,
   and disable at the bounds (focus moves to the sibling). */
(function () {
  "use strict";
  var MIN = 14, MAX = 22, STEP = 1, DEFAULT = 16;
  var KEY = "aledger-font-size";
  var theme = null, size = DEFAULT;
  try {
    theme = localStorage.getItem("hl-theme") ||
      localStorage.getItem("aledger-theme");
    var saved = parseInt(localStorage.getItem(KEY), 10);
    if (!isNaN(saved)) { size = saved; }
  } catch (e) { /* private mode: defaults still apply */ }
  if (theme === "light" || theme === "slate") {
    document.documentElement.classList.add(theme);
  }
  window.__hlTheme = theme || "dark";

  function clamp(n) {
    return Math.min(MAX, Math.max(MIN, Math.round(n)));
  }
  function apply() {
    size = clamp(size);
    document.documentElement.style.fontSize = size + "px";
    document.documentElement.dataset.fontSize = String(size);
    window.__hlFontSize = size;
  }
  apply();

  function wire() {
    var down = document.getElementById("font-decrease");
    var up = document.getElementById("font-increase");
    if (!down || !up) { return; }  /* login page: size only */
    var status = document.getElementById("font-size-status");
    function refresh(announce) {
      down.disabled = size <= MIN;
      up.disabled = size >= MAX;
      down.title = "Decrease font size (currently " +
        size + "px, minimum " + MIN + "px)";
      up.title = "Increase font size (currently " +
        size + "px, maximum " + MAX + "px)";
      if (announce && status) {
        status.textContent = "Font size " + size + " pixels";
      }
      /* A button that just disabled itself drops focus to
         <body>; hand focus to its sibling instead. */
      if (down.disabled && document.activeElement === down) {
        up.focus();
      } else if (up.disabled &&
                 document.activeElement === up) {
        down.focus();
      }
    }
    function step(delta) {
      size = clamp(size + delta);
      apply();
      try { localStorage.setItem(KEY, String(size)); }
      catch (e) { /* private mode: size lasts for the page */ }
      refresh(true);
    }
    down.addEventListener("click", function () {
      step(-STEP);
    });
    up.addEventListener("click", function () { step(STEP); });
    refresh(false);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", wire);
  } else {
    wire();
  }
})();
