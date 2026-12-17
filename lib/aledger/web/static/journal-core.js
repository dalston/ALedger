/* Journal editor pure core: Ctrl-key capture policy, visual
   selection ranges/ops, cursor-line math, fallback syntax
   highlight. No DOM access, so Node tests exercise the exact
   logic both editor engines (vim.wasm shell + built-in
   fallback) run in the browser.

   Ctrl keys: vim.wasm DOES support Ctrl — it reads DOM
   keydown events (ctrlKey included) on its hidden input and
   forwards them to Vim. What a page cannot do is take combos
   the browser/OS reserve before (or regardless of) keydown:
   Ctrl+T/N/W (+Shift variants), Ctrl+Tab/PageUp/PageDown,
   Ctrl+Shift+I/J/C (devtools), F11/F12, OS combos. For those,
   preventDefault() has nothing to act on in Chrome/Edge (no
   keydown is delivered) and does not stop Firefox either.
   Everything else Vim uses (Ctrl+R/V/D/U/O/I/[/A/X/E/Y/F/B/G/
   H/J/K/L/P/S) reaches the page when the editor is focused,
   and preventDefault() on keydown stops the browser action
   (reload, paste, bookmark, find, print, save-page...) while
   the event still propagates to vim.wasm. The only browser
   escape hatch for reserved combos is the Keyboard Lock API
   (navigator.keyboard.lock, Chromium, fullscreen only) —
   deliberately not used: trapping Ctrl+W would also trap
   the user's way out of the tab. */
(function () {
  "use strict";
  /* Combos Vim uses that we claim while the editor is focused.
     "w" is attempted too: harmless if the browser never
     delivers it, and it helps where it does (some Firefox
     configs, installed/fullscreen web apps). Ctrl+T/N are
     not Vim essentials here and stay the browser's. */
  var CAPTURE = "wrvduoi[]axeyfbghjklps";
  var RESERVED = {t: 1, n: 1, w: 1};

  function keyName(ev) {
    var k = (ev && ev.key) || "";
    if (k === "Escape") return "[";
    return k.length === 1 ? k.toLowerCase() : "";
  }
  /* True when our shell should preventDefault() this keydown:
     editor focused, plain Ctrl (no Alt/Meta — those are the
     browser/OS/app layer), and a combo Vim actually uses.
     Never stopPropagation: vim.wasm must still receive it. */
  function shouldCaptureCtrl(ev, editorFocused) {
    if (!editorFocused || !ev || !ev.ctrlKey ||
        ev.altKey || ev.metaKey) return false;
    var k = keyName(ev);
    return !!k && CAPTURE.indexOf(k) >= 0;
  }
  /* Combos browsers reserve; capture above is best-effort. */
  function isBrowserReserved(ev) {
    if (!ev || !ev.ctrlKey || ev.altKey || ev.metaKey)
      return false;
    return !!RESERVED[keyName(ev)];
  }
  function isEditorTarget(el) {
    if (!el) return false;
    if (el.id === "vim-input" || el.id === "journal-text")
      return true;
    return !!(el.closest &&
      el.closest("#journal-vim,#journal-fallback"));
  }
  /* Global app shortcuts (single keys, Alt panels, ...) must
     never fire while the editor owns the keyboard. The journal
     page loads none of keys.js/app.js/interact.js, and this
     predicate is the guard any future handler must apply. */
  function suppressGlobalShortcut(ev, editorFocused) {
    return !!editorFocused;
  }
  function lineStart(text, pos) {
    return text.lastIndexOf("\n", pos - 1) + 1;
  }
  function lineEnd(text, pos) {
    var i = text.indexOf("\n", pos);
    return i < 0 ? text.length : i;
  }
  function cursorLine(text, pos) {
    var n = 1, i = text.indexOf("\n");
    pos = Math.max(0, Math.min(text.length, pos));
    while (i >= 0 && i < pos) {
      n += 1; i = text.indexOf("\n", i + 1);
    }
    return n;
  }
  /* Visual selection range, end-exclusive for slicing.
     Charwise is inclusive of both endpoint chars (Vim v);
     linewise covers whole lines incl. the trailing newline
     (Vim V), except a final line without one. */
  function visualRange(text, anchor, cursor, linewise) {
    var lo = Math.min(anchor, cursor);
    var hi = Math.max(anchor, cursor);
    if (linewise) {
      var s = lineStart(text, lo);
      var e = lineEnd(text, hi);
      return {start: s, end: Math.min(text.length, e + 1),
        linewise: true};
    }
    return {start: lo,
      end: Math.min(text.length, hi + 1), linewise: false};
  }
  /* Apply a visual operator: y yank, d/x delete, c change
     (delete + insert). Returns new text/register/cursor/mode;
     yank leaves text and cursor at the selection start. */
  function applyVisualOp(text, anchor, cursor, linewise, op) {
    var r = visualRange(text, anchor, cursor, linewise);
    var data = text.slice(r.start, r.end);
    if (op === "y")
      return {text: text, register: data, cursor: r.start,
        mode: "normal", range: r};
    var next = text.slice(0, r.start) + text.slice(r.end);
    var cur = Math.min(r.start, next.length);
    return {text: next, register: data, cursor: cur,
      mode: op === "c" ? "insert" : "normal", range: r};
  }
  /* Visual column of pos within its line, tabs to tabstop. */
  function visualColumn(text, pos, tabstop) {
    var col = 0, s = lineStart(text, pos);
    for (var i = s; i < pos && i < text.length; i++)
      col += text[i] === "\t"
        ? tabstop - (col % tabstop) : 1;
    return col;
  }
  function esc(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
  }
  function highlightLine(line, filetype) {
    var out = esc(line);
    if (filetype === "journal") {
      out = out
        .replace(/^(\d{4}-\d\d-\d\d)/,
          '<span class="hl-date">$1</span>')
        .replace(/^(\s+)(\S[^$€£¥₪\d]*?)(\s{2,})/,
          '$1<span class="hl-account">$2</span>$3')
        .replace(/([$€£¥₪]-?[\d,]+\.\d\d|-?[\d,]+\.\d\d\s?[A-Z]{3})/g,
          '<span class="hl-amount">$1</span>')
        .replace(/^(include|account|commodity|P|payee|tag)\b.*/,
          '<span class="hl-directive">$&</span>')
        .replace(/(;.*)$/, '<span class="hl-comment">$1</span>');
    } else if (filetype === "rules") {
      out = out
        .replace(/^(if|account2|date-format|skip|fields)\b/,
          '<span class="hl-directive">$1</span>')
        .replace(/(#.*)$/, '<span class="hl-comment">$1</span>');
    } else if (filetype === "yaml") {
      out = out
        .replace(/^(\s*-?\s*)([\w.-]+)(:)/,
          '$1<span class="hl-key">$2</span>$3')
        .replace(/(#.*)$/, '<span class="hl-comment">$1</span>');
    } else if (filetype === "md") {
      out = out
        .replace(/^(#{1,6} .*)$/,
          '<span class="hl-heading">$1</span>')
        .replace(/(`[^`]+`)/g,
          '<span class="hl-string">$1</span>');
    } else if (filetype === "csv") {
      out = out.replace(/("[^"]*")/g,
        '<span class="hl-string">$1</span>');
    }
    return out || " ";
  }

  /* Shared normal/visual motions. Null = not a motion. */
  function motionPos(text, k, pos) {
    var col, next, prevEnd, m, head;
    switch (k) {
      case "h": case "ArrowLeft": return pos - 1;
      case "l": case "ArrowRight": return pos + 1;
      case "j": case "ArrowDown":
        col = pos - lineStart(text, pos);
        next = lineEnd(text, pos) + 1;
        return next > text.length ? pos
          : Math.min(next + col, lineEnd(text, next));
      case "k": case "ArrowUp":
        col = pos - lineStart(text, pos);
        prevEnd = lineStart(text, pos) - 1;
        return prevEnd < 0 ? pos
          : Math.min(lineStart(text, prevEnd) + col, prevEnd);
      case "0": return lineStart(text, pos);
      case "$":
        return Math.max(lineStart(text, pos),
          lineEnd(text, pos) - 1);
      case "G": return lineStart(text, text.length);
      case "w":
        m = /\s\S/.exec(text.slice(pos + 1));
        return m ? pos + 1 + m.index + 1 : pos;
      case "b":
        head = text.slice(0, pos).replace(/\s+$/, "");
        return Math.max(head.lastIndexOf(" "),
          head.lastIndexOf("\n")) + 1;
    }
    return null;
  }
  /* Gutter numbers: one block span per line (CSS pins each to
     exactly one line-height), error + current-line classes. */
  function gutterHtml(count, errorLines, curLine) {
    var out = [];
    for (var n = 1; n <= count; n++) {
      var cls = [];
      if (errorLines[n]) cls.push("err-line");
      if (n === curLine) cls.push("cur-line");
      out.push("<span" + (cls.length
        ? ' class="' + cls.join(" ") + '"' : "") +
        ">" + n + "</span>");
    }
    return out.join("");
  }

  var core = {shouldCaptureCtrl: shouldCaptureCtrl,
    isBrowserReserved: isBrowserReserved,
    isEditorTarget: isEditorTarget,
    suppressGlobalShortcut: suppressGlobalShortcut,
    cursorLine: cursorLine, visualRange: visualRange,
    applyVisualOp: applyVisualOp,
    visualColumn: visualColumn,
    lineStart: lineStart, lineEnd: lineEnd,
    highlightLine: highlightLine,
    motionPos: motionPos, gutterHtml: gutterHtml};
  if (typeof window !== "undefined")
    window.hlJournalCore = core;
  if (typeof module !== "undefined" && module.exports)
    module.exports = core;
})();
