/* Built-in fallback editor: aligned gutter (bold current line),
   square block cursor, highlight, vim subset: normal/insert/
   visual (v/V, y/d/x/c, o, Esc), hjkl, i a A I o O, x, dd/yy/p,
   u, Ctrl+R/D/U/[, gg G 0 $ w b, marks, registers, :w, Ctrl+S.
   Not: visual-block/counts/objects/search/macros (vim.wasm).
   Pure logic: journal-core.js; cursor overlay: journal-cursor.js. */
(function () {
  "use strict";
  var core = window.hlJournalCore;
  var $ = function (id) { return document.getElementById(id); };
  var text = $("journal-text"), hl = $("journal-highlight");
  var gutter = $("journal-gutter"), status = $("journal-status");
  var modeEl = $("journal-mode");
  var lineEl = $("journal-cursor-line"), blockEl = $("journal-block-cursor");
  if (!text || !core) return;
  var mode = "normal", filetype = "journal", readonly = false;
  var errorLines = {}, marks = {}, registers = {};
  var pending = "", register = '"', undoStack = [], redoStack = [];
  var visualAnchor = -1, visualCursor = 0;
  var cursor = window.hlJournalCursor.create(text, gutter, lineEl, blockEl);
  var api = {onSave: null, onChange: null};
  function isVisual() { return mode === "visual" || mode === "visual-line"; }
  function cursorPos() { return isVisual() ? visualCursor : text.selectionStart; }
  function render() {
    var lines = text.value.split("\n");
    hl.innerHTML = lines.map(function (l) {
      return core.highlightLine(l, filetype);
    }).join("\n") + "\n";
    gutter.innerHTML = core.gutterHtml( lines.length, errorLines, cursor.line());
    syncScroll();
  }
  function metrics() { return cursor.metrics(); }
  function updateCursor() { cursor.update(cursorPos(), mode, readonly); }
  function syncScroll() {
    hl.scrollTop = text.scrollTop;
    hl.scrollLeft = text.scrollLeft;
    gutter.scrollTop = text.scrollTop;
    gutter.scrollLeft = 0; /* numbers never scroll sideways */
    updateCursor();
  }
  function setMode(m) {
    mode = m; pending = "";
    if (modeEl) modeEl.textContent = readonly ? "READ-ONLY" : m.toUpperCase();
    status.textContent = readonly ? "read-only (archived or Read-Only toggle)"
      : m === "insert" ? "-- INSERT -- (Esc for normal)"
      : isVisual() ? "-- " + m.toUpperCase() +
          " -- y yank · d/x delete · c change · Esc exit"
      : "normal: hjkl move · v/V visual · i insert · dd/yy/p · :w";
    updateCursor();
  }
  function lineStart(p) { return core.lineStart(text.value, p); }
  function lineEnd(p) { return core.lineEnd(text.value, p); }
  function move(pos) {
    pos = Math.max(0, Math.min(text.value.length, pos));
    text.setSelectionRange(pos, pos);
    updateCursor();
  }
  function snapshot() {
    undoStack.push({v: text.value, p: cursorPos()});
    if (undoStack.length > 100) undoStack.shift();
    redoStack = [];
  }
  function changed() { render(); if (api.onChange) api.onChange(); }
  function yankLine(cut) {
    var s = lineStart(text.selectionStart);
    var e = lineEnd(text.selectionStart);
    registers[register] = text.value.slice(s, e) + "\n";
    if (cut && !readonly) {
      snapshot();
      text.value = text.value.slice(0, s) +
        text.value.slice(Math.min(text.value.length, e + 1));
      move(Math.min(s, text.value.length));
      changed();
    }
    register = '"';
  }
  function paste(before) {
    if (readonly) return;
    var data = registers[register] || "";
    register = '"';
    if (!data) return;
    snapshot();
    var at = before ? lineStart(text.selectionStart) : Math.min(text.value.length,
          lineEnd(text.selectionStart) + 1);
    text.value = text.value.slice(0, at) + data + text.value.slice(at);
    move(at); changed();
  }
  function command(cmd) {
    if (cmd === "w" || cmd === "wq") {
      if (api.onSave) api.onSave();
    } else if (cmd === "q" || cmd === "q!") {
      status.textContent = "use the nav to leave; unsaved changes stay in page";
    } else if (/^\d+$/.test(cmd)) {
      api.gotoLine(Number(cmd), 1);
    } else {
      status.textContent = "unknown command :" + cmd + " (supported: w, wq, q, <line>)";
    }
  }
  function startVisual(linewise) {
    visualAnchor = text.selectionStart;
    visualCursor = visualAnchor;
    setMode(linewise ? "visual-line" : "visual");
    extendVisual();
  }
  function extendVisual() {
    var r = core.visualRange(text.value, visualAnchor,
      visualCursor, mode === "visual-line");
    text.setSelectionRange(r.start, r.end);
    updateCursor();
  }
  function exitVisual() {
    var pos = visualCursor; setMode("normal"); move(pos); }
  function visualOp(op) {
    if (readonly && op !== "y") { exitVisual(); return; }
    if (op !== "y") snapshot();
    var r = core.applyVisualOp(text.value, visualAnchor,
      visualCursor, mode === "visual-line", op);
    registers[register] = r.register; register = '"';
    text.value = r.text;
    setMode(r.mode); move(r.cursor);
    if (op !== "y") changed();
    updateCursor();
  }
  function visualKey(ev) {
    var k = ev.key;
    if (pending === '"' && /^[a-z]$/.test(k)) { register = k; pending = ""; return true; }
    if (pending === "g" && k === "g") {
      visualCursor = 0; pending = ""; extendVisual();
      return true;
    }
    pending = "";
    if (k === "Escape") { exitVisual(); return true; }
    if (k === "v" || k === "V") {
      var want = k === "V" ? "visual-line" : "visual";
      if (mode === want) exitVisual();
      else { setMode(want); extendVisual(); }
      return true;
    }
    if ("ydxc".indexOf(k) >= 0 && k.length === 1) { visualOp(k); return true; }
    if (k === "o") {
      var t = visualAnchor;
      visualAnchor = visualCursor; visualCursor = t;
      extendVisual(); return true;
    }
    if (k === '"' || k === "g") { pending = k; return true; }
    var pos = core.motionPos(text.value, k, visualCursor);
    if (pos !== null) {
      visualCursor = Math.max(0, Math.min(text.value.length, pos));
      extendVisual();
    }
    return true; /* visual swallows other keys, like Vim */
  }
  function normalKey(ev) {
    var k = ev.key, pos = text.selectionStart;
    if (pending === '"' && /^[a-z]$/.test(k)) { register = k; pending = ""; return true; }
    if (pending === "m" && /^[a-z]$/.test(k)) { marks[k] = pos; pending = ""; return true; }
    if (pending === "'" && /^[a-z]$/.test(k)) {
      if (marks[k] !== undefined) move(marks[k]);
      pending = ""; return true;
    }
    if (pending === "d" && k === "d") { yankLine(true); pending = ""; return true; }
    if (pending === "y" && k === "y") { yankLine(false); pending = ""; return true; }
    if (pending === "g" && k === "g") { move(0); pending = ""; return true; }
    if (pending === ":") {
      if (k === "Enter") {
        command(status.dataset.cmd || "");
        pending = ""; setMode("normal");
      } else if (k === "Escape") {
        pending = ""; setMode("normal");
      } else if (k === "Backspace") {
        status.dataset.cmd = (status.dataset.cmd || "").slice(0, -1);
        status.textContent = ":" + status.dataset.cmd;
      } else if (k.length === 1) {
        status.dataset.cmd = (status.dataset.cmd || "") + k;
        status.textContent = ":" + status.dataset.cmd;
      }
      return true;
    }
    pending = "";
    var dest = core.motionPos(text.value, k, pos);
    if (dest !== null) { move(dest); return true; }
    switch (k) {
      case "v": startVisual(false); break;
      case "V": startVisual(true); break;
      case "i": if (!readonly) setMode("insert"); break;
      case "a":
        if (!readonly) { move(pos + 1); setMode("insert"); }
        break;
      case "A":
        if (!readonly) { move(lineEnd(pos)); setMode("insert"); }
        break;
      case "I":
        if (!readonly) { move(lineStart(pos)); setMode("insert"); }
        break;
      case "o": case "O":
        if (readonly) break;
        snapshot();
        var at = k === "o" ? lineEnd(pos) : lineStart(pos);
        text.value = text.value.slice(0, at) + "\n" + text.value.slice(at);
        move(k === "o" ? at + 1 : at);
        changed(); setMode("insert"); break;
      case "x":
        if (readonly || pos >= lineEnd(pos)) break;
        snapshot();
        text.value = text.value.slice(0, pos) + text.value.slice(pos + 1);
        move(pos); changed(); break;
      case "p": paste(false); break;
      case "P": paste(true); break;
      case "u": {
        var prev = undoStack.pop();
        if (prev && !readonly) {
          redoStack.push({v: text.value, p: pos});
          text.value = prev.v; move(prev.p); changed();
        } break; }
      case "d": case "y": case "g": case "m":
      case "'": case '"': pending = k; break;
      case ":":
        pending = ":"; status.dataset.cmd = "";
        status.textContent = ":"; break;
      default: return k.length === 1;
    }
    return true;
  }
  /* Ctrl combos Vim uses: claim them (preventDefault) so the
     browser does not reload/bookmark/paste instead. Reserved
     combos (Ctrl+W/T/N) may never reach us — see core/docs. */
  function ctrlKey(ev) {
    var k = ev.key.toLowerCase();
    if (k === "s") { if (api.onSave) api.onSave(); return; }
    if (k === "[") {
      if (isVisual()) exitVisual();
      else if (mode === "insert") setMode("normal");
      return;
    }
    if (k === "v" && mode === "normal") { startVisual(false); return; }
    if (k === "d" || k === "u") {
      var step = k === "d" ? "j" : "k", pos = cursorPos();
      for (var i = 0; i < 10; i++) pos = core.motionPos(text.value, step, pos);
      if (isVisual()) { visualCursor = pos; extendVisual(); }
      else move(pos);
      return;
    }
    if (k === "r" && mode === "normal") {
      var next = redoStack.pop();
      if (next && !readonly) {
        undoStack.push({v: text.value, p: cursorPos()});
        text.value = next.v; move(next.p); changed();
      }
      return;
    }
    if (core.isBrowserReserved(ev)) status.textContent = "Ctrl+" + k.toUpperCase() +
        " is reserved by the browser (tab/window) — " + "the page cannot capture it";
  }
  text.addEventListener("keydown", function (ev) {
    if (core.shouldCaptureCtrl(ev, true)) { ev.preventDefault(); ctrlKey(ev); return; }
    if (mode === "insert") {
      if (ev.key === "Escape") { ev.preventDefault(); setMode("normal"); }
      return;
    }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (isVisual() ? visualKey(ev) : normalKey(ev)) ev.preventDefault();
  });
  text.addEventListener("input", changed);
  text.addEventListener("scroll", syncScroll);
  text.addEventListener("keyup", updateCursor);
  text.addEventListener("click", function () {
    if (isVisual()) setMode("normal"); updateCursor(); });
  document.addEventListener("selectionchange", function () {
    if (document.activeElement === text && !isVisual()) updateCursor(); });
  api.setText = function (value, path) {
    text.value = value || "";
    var ext = (path || "").split(".").pop().toLowerCase();
    filetype = {journal: "journal", hledger: "journal", rules: "rules",
      yaml: "yaml", yml: "yaml", csv: "csv", md: "md"}[ext] || "journal";
    undoStack = []; redoStack = []; marks = {}; cursor.reset();
    render(); setMode("normal"); move(0);
  };
  api.getText = function () { return text.value; };
  api.gotoLine = function (line, col) {
    var lines = text.value.split("\n"), pos = 0;
    for (var i = 0; i < Math.min(line - 1, lines.length); i++) pos += lines[i].length + 1;
    if (isVisual()) setMode("normal");
    move(pos + Math.max(0, (col || 1) - 1));
    text.scrollTop = Math.max(0, (line - 4) * metrics().lh);
    syncScroll(); text.focus();
  };
  api.setErrorLines = function (items, path) {
    errorLines = {};
    (items || []).forEach(function (it) {
      if (it.file === path) errorLines[it.line] = true; });
    render();
  };
  api.setReadonly = function (ro) {
    readonly = !!ro; text.readOnly = readonly; setMode(mode); };
  api.focus = function () { text.focus(); };
  window.hlJournalEditor = api;
  render(); setMode("normal");
})();
