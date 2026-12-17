/* ALedger shared keyboard predicates — one definition for
   every interface widget (accounts, transactions, rules,
   import, shell panels) so shortcuts cannot drift apart.
   Alt+Shift+A IS distinguishable from Shift+A in a browser:
   KeyboardEvent.altKey is true only with Alt held, while
   shiftKey/key report the shifted letter either way. */
(function () {
  "use strict";
  function isTyping(el) {
    if (!el) return false;
    var tag = (el.tagName || "").toLowerCase();
    return tag === "input" || tag === "textarea" ||
      tag === "select" || !!el.isContentEditable;
  }
  function isInteractive(el) {
    return !!(el && el.closest &&
      el.closest("a,button,input,textarea,select," +
        "[contenteditable='true']"));
  }
  /* Alt+Shift+A: clear all filters except the time range.
     Plain Alt+A and plain Shift+A deliberately do NOT match. */
  function isClearFilters(ev) {
    return !!ev.altKey && !!ev.shiftKey && !ev.ctrlKey &&
      !ev.metaKey &&
      (ev.code === "KeyA" || ev.key === "A" || ev.key === "a");
  }
  /* Alt+[ Accounts · Alt+] right-hand panel · Alt+| main.
     "|" is Alt+Shift+\ on most layouts: match the produced
     character, with code+shift as fallback for layouts where
     Alt changes the character. */
  function panelFocus(ev) {
    if (!ev.altKey || ev.ctrlKey || ev.metaKey) return null;
    if (!ev.shiftKey &&
        (ev.key === "[" || ev.code === "BracketLeft"))
      return "accounts";
    if (!ev.shiftKey &&
        (ev.key === "]" || ev.code === "BracketRight"))
      return "detail";
    if (ev.key === "|" ||
        (ev.shiftKey && ev.code === "Backslash"))
      return "main";
    return null;
  }
  /* Alt+, toggles Settings mode (the gear). No collision:
     plain "," and Ctrl+, are untouched. */
  function isSettingsToggle(ev) {
    return !!ev.altKey && !ev.ctrlKey && !ev.metaKey &&
      !ev.shiftKey &&
      (ev.key === "," || ev.code === "Comma");
  }
  /* Plain Space only: no modifiers (Shift+Space pages up). */
  function isSpaceToggle(ev) {
    return !ev.altKey && !ev.ctrlKey && !ev.metaKey &&
      !ev.shiftKey && (ev.key === " " || ev.code === "Space");
  }
  /* Wire Alt+[/]/| to shell panel-focus hooks. Works from
     text fields (that is the point of a panel jump), but not
     over an open help/entry overlay. */
  function wirePanelFocus(hooks) {
    document.addEventListener("keydown", function (ev) {
      var panel = panelFocus(ev);
      if (!panel || !hooks[panel]) return;
      var help = document.getElementById("help-overlay");
      var entry = document.getElementById("entry-panel");
      if ((help && help.classList.contains("open")) ||
          (entry && entry.classList.contains("open"))) return;
      ev.preventDefault();
      hooks[panel]();
    });
  }
  window.hlKeys = {isTyping: isTyping,
    isInteractive: isInteractive,
    isClearFilters: isClearFilters,
    panelFocus: panelFocus, isSpaceToggle: isSpaceToggle,
    isSettingsToggle: isSettingsToggle,
    wirePanelFocus: wirePanelFocus};
})();
