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
  /* Alt+T: edit the period-bar date range (T for time).
     Plain t/T is tag (txnActionKey) / calendar today, and
     Alt+Shift+T is send-transactions (panel-send.js): the
     !shiftKey here keeps all three apart. Ctrl/Cmd+T (new
     tab) does not match; code KeyT so macOS Option+T
     (which types a glyph) still matches. */
  function isDateRangeKey(ev) {
    return !!ev.altKey && !ev.shiftKey && !ev.ctrlKey &&
      !ev.metaKey &&
      (ev.code === "KeyT" || ev.key === "t" || ev.key === "T");
  }
  /* Transaction-line actions on the focused/highlighted row:
     E edit · T tag · I AI suggestion · Delete (prompted).
     Alt+Shift+Delete deletes with NO prompt — the only
     bypass; plain Shift+Delete / Alt+Delete do not match
     either predicate, so they can never delete silently. */
  function isDeleteKey(ev) {
    return !ev.altKey && !ev.shiftKey && !ev.ctrlKey &&
      !ev.metaKey && ev.key === "Delete";
  }
  function isBypassDelete(ev) {
    return !!ev.altKey && !!ev.shiftKey && !ev.ctrlKey &&
      !ev.metaKey && ev.key === "Delete";
  }
  /* Shift+E toggles Editing mode. Plain e (or CapsLock E
     without Shift) edits the highlighted transaction;
     the shiftKey check keeps the two apart. */
  function isEditModeToggle(ev) {
    return !!ev.shiftKey && !ev.altKey && !ev.ctrlKey &&
      !ev.metaKey &&
      (ev.code === "KeyE" || ev.key === "E" || ev.key === "e");
  }
  function txnActionKey(ev) {
    if (isBypassDelete(ev)) return "delete-bypass";
    if (isDeleteKey(ev)) return "delete";
    if (ev.altKey || ev.ctrlKey || ev.metaKey) return null;
    if (isEditModeToggle(ev)) return null;
    if (!ev.shiftKey && (ev.key === "e" || ev.key === "E"))
      return "edit";
    if (ev.key === "t" || ev.key === "T") return "tag";
    if (ev.key === "i" || ev.key === "I") return "ai";
    if (!ev.shiftKey && (ev.key === "n" || ev.key === "N"))
      return "note";
    return null;
  }
  /* List navigation shared by Assign + Rules (one motion
     language): ↑/↓ + j/k step, PgUp/PgDn page, Home/End and
     gg/G ends, Ctrl+D/U half-page, Ctrl+F/B full page.
     Returns {kind:"delta",delta} | {kind:"page",dir,half} |
     {kind:"top"|"bottom"} | {kind:"g"} (caller runs the gg
     pending-key sequence) | null. Shift is allowed on the
     arrow/page/Home/End keys so callers can extend a
     selection; plain j/k only (J/K stay type-to-assign in
     Assign). Callers must not invoke this while typing in a
     text field/autocomplete/dialog — vim motions are for
     the list, never for text entry. */
  function listNav(ev) {
    if (!ev || ev.altKey || ev.metaKey) return null;
    if (ev.ctrlKey) {
      if (ev.shiftKey) return null;
      var ck = (ev.key || "").toLowerCase();
      if (ck === "d") return {kind: "page", dir: 1, half: true};
      if (ck === "u") return {kind: "page", dir: -1, half: true};
      if (ck === "f") return {kind: "page", dir: 1, half: false};
      if (ck === "b") return {kind: "page", dir: -1, half: false};
      return null;
    }
    switch (ev.key) {
      case "ArrowDown": return {kind: "delta", delta: 1};
      case "ArrowUp": return {kind: "delta", delta: -1};
      case "PageDown": return {kind: "page", dir: 1, half: false};
      case "PageUp": return {kind: "page", dir: -1, half: false};
      case "Home": return {kind: "top"};
      case "End": return {kind: "bottom"};
      case "j": return ev.shiftKey ? null : {kind: "delta", delta: 1};
      case "k": return ev.shiftKey ? null : {kind: "delta", delta: -1};
      case "g": return ev.shiftKey ? null : {kind: "g"};
      case "G": return ev.shiftKey ? {kind: "bottom"} : null;
      default: return null;
    }
  }
  /* Page size = rows that fit the scroll viewport (at
     least 1); half-page is half of that, rounded up. Pure
     math, node-tested. */
  function pageStep(viewportH, rowH, half) {
    var rows = rowH > 0 ? Math.floor(viewportH / rowH) : 10;
    rows = Math.max(1, rows);
    return half ? Math.max(1, Math.ceil(rows / 2)) : rows;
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
  /* Wire Shift+E to the shell edit-mode toggle. Never while
     typing, never in the Files editor, never over help/
     entry overlays. */
  function wireEditModeToggle(toggle) {
    document.addEventListener("keydown", function (ev) {
      if (!isEditModeToggle(ev) || isTyping(ev.target)) return;
      if (ev.target.closest && ev.target.closest(
          "#journal-editor, #vim-canvas, .journal-editor"))
        return;
      var help = document.getElementById("help-overlay");
      var entry = document.getElementById("entry-panel");
      if ((help && help.classList.contains("open")) ||
          (entry && entry.classList.contains("open"))) return;
      ev.preventDefault();
      toggle();
    });
  }
  window.hlKeys = {isTyping: isTyping,
    isInteractive: isInteractive,
    isClearFilters: isClearFilters,
    panelFocus: panelFocus, isSpaceToggle: isSpaceToggle,
    isSettingsToggle: isSettingsToggle,
    isDateRangeKey: isDateRangeKey,
    isDeleteKey: isDeleteKey, isBypassDelete: isBypassDelete,
    isEditModeToggle: isEditModeToggle,
    txnActionKey: txnActionKey, listNav: listNav,
    pageStep: pageStep,
    wireEditModeToggle: wireEditModeToggle,
    wirePanelFocus: wirePanelFocus};
  if (typeof module !== "undefined" && module.exports)
    module.exports = window.hlKeys;
})();
