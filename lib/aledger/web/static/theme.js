/* Theme init — blocking, before paint (no FOUC).
   Original keys: hl-theme (dark|light|slate). Reads the newer
   aledger-theme (dark|light) as a fallback. */
(function () {
  var theme = null;
  try {
    theme = localStorage.getItem("hl-theme") ||
      localStorage.getItem("aledger-theme");
  } catch (e) { /* private mode */ }
  if (theme === "light" || theme === "slate") {
    document.documentElement.classList.add(theme);
  }
  window.__hlTheme = theme || "dark";
})();
