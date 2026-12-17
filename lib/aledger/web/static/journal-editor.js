/* Built-in fallback editor: line numbers, syntax highlight
   (journal/rules/yaml/csv/md), go-to-line, basic vim keys.
   Vim subset that works: normal/insert modes, hjkl + arrows,
   i a A I o O, Esc, x, dd, yy, p, P, u (undo), gg, G, 0, $,
   w, b, marks m{a-z} / '{a-z}, registers "{a-z} before
   dd/yy/p, :w / :wq / :q in the status line, Ctrl+S save.
   Not implemented: visual mode, counts, text objects, search,
   macros, splits/tabs (vim.wasm provides those). */
(function () {
  "use strict";
  var text = document.getElementById("journal-text");
  var hl = document.getElementById("journal-highlight");
  var gutter = document.getElementById("journal-gutter");
  var status = document.getElementById("journal-status");
  var modeEl = document.getElementById("journal-mode");
  if (!text) return;
  var mode = "normal", filetype = "journal", readonly = false;
  var errorLines = {}, marks = {}, registers = {};
  var pending = "", register = '"', undoStack = [];
  var api = {onSave: null, onChange: null};

  function esc(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
  }
  function highlightLine(line) {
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
  function render() {
    var lines = text.value.split("\n");
    hl.innerHTML = lines.map(highlightLine).join("\n") + "\n";
    gutter.innerHTML = lines.map(function (_, i) {
      var n = i + 1;
      return errorLines[n]
        ? '<span class="err-line">' + n + "</span>" : n;
    }).join("\n");
    syncScroll();
  }
  function syncScroll() {
    hl.scrollTop = text.scrollTop;
    hl.scrollLeft = text.scrollLeft;
    gutter.scrollTop = text.scrollTop;
  }
  function setMode(m) {
    mode = m; pending = "";
    if (modeEl) modeEl.textContent =
      readonly ? "READ-ONLY" : m.toUpperCase();
    status.textContent = readonly
      ? "read-only (archived or Read-Only toggle)"
      : m === "insert" ? "-- INSERT -- (Esc for normal)"
      : "normal: hjkl move · i insert · dd/yy/p · :w save";
  }
  function lineStart(pos) {
    return text.value.lastIndexOf("\n", pos - 1) + 1;
  }
  function lineEnd(pos) {
    var i = text.value.indexOf("\n", pos);
    return i < 0 ? text.value.length : i;
  }
  function move(pos) {
    pos = Math.max(0, Math.min(text.value.length, pos));
    text.setSelectionRange(pos, pos);
  }
  function snapshot() {
    undoStack.push({v: text.value, p: text.selectionStart});
    if (undoStack.length > 100) undoStack.shift();
  }
  function changed() {
    render();
    if (api.onChange) api.onChange();
  }
  function yankLine(cut) {
    var s = lineStart(text.selectionStart);
    var e = lineEnd(text.selectionStart);
    registers[register] = text.value.slice(s, e) + "\n";
    if (cut && !readonly) {
      snapshot();
      var end = Math.min(text.value.length, e + 1);
      text.value = text.value.slice(0, s) +
        text.value.slice(end);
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
    var at = before ? lineStart(text.selectionStart)
      : Math.min(text.value.length,
          lineEnd(text.selectionStart) + 1);
    text.value = text.value.slice(0, at) + data +
      text.value.slice(at);
    move(at);
    changed();
  }
  function command(cmd) {
    if (cmd === "w" || cmd === "wq") {
      if (api.onSave) api.onSave();
    } else if (cmd === "q" || cmd === "q!") {
      status.textContent =
        "use the nav to leave; unsaved changes stay in page";
    } else if (/^\d+$/.test(cmd)) {
      api.gotoLine(Number(cmd), 1);
    } else {
      status.textContent = "unknown command :" + cmd +
        " (supported: w, wq, q, <line>)";
    }
  }
  function normalKey(ev) {
    var k = ev.key, pos = text.selectionStart;
    if (pending === '"' && /^[a-z]$/.test(k)) {
      register = k; pending = ""; return true;
    }
    if (pending === "m" && /^[a-z]$/.test(k)) {
      marks[k] = pos; pending = ""; return true;
    }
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
      } else if (k === "Escape") { pending = ""; setMode("normal"); }
      else if (k === "Backspace") {
        status.dataset.cmd = (status.dataset.cmd || "").slice(0, -1);
        status.textContent = ":" + status.dataset.cmd;
      } else if (k.length === 1) {
        status.dataset.cmd = (status.dataset.cmd || "") + k;
        status.textContent = ":" + status.dataset.cmd;
      }
      return true;
    }
    pending = "";
    switch (k) {
      case "h": case "ArrowLeft": move(pos - 1); break;
      case "l": case "ArrowRight": move(pos + 1); break;
      case "j": case "ArrowDown": {
        var col = pos - lineStart(pos);
        var next = lineEnd(pos) + 1;
        move(Math.min(next + col, lineEnd(next))); break; }
      case "k": case "ArrowUp": {
        var c2 = pos - lineStart(pos);
        var prevEnd = lineStart(pos) - 1;
        if (prevEnd < 0) break;
        move(Math.min(lineStart(prevEnd) + c2, prevEnd)); break; }
      case "0": move(lineStart(pos)); break;
      case "$": move(Math.max(lineStart(pos), lineEnd(pos) - 1)); break;
      case "G": move(lineStart(text.value.length)); break;
      case "w": {
        var m = /\s\S/.exec(text.value.slice(pos + 1));
        if (m) move(pos + 1 + m.index + 1); break; }
      case "b": {
        var head = text.value.slice(0, pos).replace(/\s+$/, "");
        var i = head.lastIndexOf(" ");
        var nl = head.lastIndexOf("\n");
        move(Math.max(i, nl) + 1); break; }
      case "i": if (!readonly) setMode("insert"); break;
      case "a": if (!readonly) { move(pos + 1); setMode("insert"); } break;
      case "A": if (!readonly) { move(lineEnd(pos)); setMode("insert"); } break;
      case "I": if (!readonly) { move(lineStart(pos)); setMode("insert"); } break;
      case "o": case "O":
        if (readonly) break;
        snapshot();
        var at = k === "o" ? lineEnd(pos) : lineStart(pos);
        text.value = text.value.slice(0, at) + "\n" +
          text.value.slice(at);
        move(k === "o" ? at + 1 : at);
        changed(); setMode("insert"); break;
      case "x":
        if (readonly || pos >= lineEnd(pos)) break;
        snapshot();
        text.value = text.value.slice(0, pos) +
          text.value.slice(pos + 1);
        move(pos); changed(); break;
      case "p": paste(false); break;
      case "P": paste(true); break;
      case "u": {
        var prev = undoStack.pop();
        if (prev && !readonly) {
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
  text.addEventListener("keydown", function (ev) {
    if ((ev.ctrlKey || ev.metaKey) && ev.key === "s") {
      ev.preventDefault();
      if (api.onSave) api.onSave();
      return;
    }
    if (mode === "insert") {
      if (ev.key === "Escape") {
        ev.preventDefault(); setMode("normal");
      }
      return;
    }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (normalKey(ev)) ev.preventDefault();
  });
  text.addEventListener("input", changed);
  text.addEventListener("scroll", syncScroll);

  api.setText = function (value, path) {
    text.value = value || "";
    var ext = (path || "").split(".").pop().toLowerCase();
    filetype = {journal: "journal", hledger: "journal",
      rules: "rules", yaml: "yaml", yml: "yaml",
      csv: "csv", md: "md"}[ext] || "journal";
    undoStack = []; marks = {};
    render(); setMode("normal");
  };
  api.getText = function () { return text.value; };
  api.gotoLine = function (line, col) {
    var lines = text.value.split("\n");
    var pos = 0;
    for (var i = 0; i < Math.min(line - 1, lines.length); i++)
      pos += lines[i].length + 1;
    move(pos + Math.max(0, (col || 1) - 1));
    var lh = 24;
    text.scrollTop = Math.max(0, (line - 4) * lh);
    syncScroll(); text.focus();
  };
  api.setErrorLines = function (items, path) {
    errorLines = {};
    (items || []).forEach(function (it) {
      if (it.file === path) errorLines[it.line] = true;
    });
    render();
  };
  api.setReadonly = function (ro) {
    readonly = !!ro;
    text.readOnly = readonly;
    setMode(mode);
  };
  api.focus = function () { text.focus(); };
  window.hlJournalEditor = api;
  render(); setMode("normal");
})();
