/* vim.wasm loader (unmodified upstream, pinned CDN via the
   same-origin proxy /journal/vim-wasm/). Configured only via
   generated vimrc + start({files, dirs, cmdArgs}) + the
   jsevalfunc save/fetch hooks. Any failure -> built-in
   fallback editor with a banner saying why.
   Keys: vim.wasm reads keydown on #vim-input (Ctrl included,
   visual v/V included) — our shell never intercepts plain
   keys. It only preventDefault()s Ctrl combos Vim uses while
   the editor is focused (journal-core policy), without
   stopPropagation, so Vim still receives them and the
   browser does not reload/bookmark/paste instead. Reserved
   combos (Ctrl+W/T/N) cannot be captured; see docs. Focus:
   clicking the canvas or opening a file refocuses #vim-input
   (a click on tree/toolbar otherwise strands the keyboard,
   which looks exactly like "v/V do nothing"). */
(function () {
  "use strict";
  var J = window.hlJournal;
  if (!J) return;
  var boot = J.boot, state = J.state;
  var btn = document.getElementById("journal-engine");
  var vim = null, started = false;

  function reason() {
    if (typeof SharedArrayBuffer === "undefined" ||
        typeof Atomics === "undefined")
      return "this browser has no SharedArrayBuffer/Atomics";
    if (!window.crossOriginIsolated)
      return "page is not cross-origin isolated " +
        "(COOP/COEP headers missing or blocked)";
    if (window.matchMedia("(max-width: 720px)").matches)
      return "small screen: built-in editor is easier here";
    return "";
  }
  function flatten(nodes, acc) {
    (nodes || []).forEach(function (n) {
      acc.push(n.relpath + (n.kind === "dir" ? "/" : ""));
      flatten(n.children, acc);
    });
    return acc;
  }
  function quickfixText() {
    return state.lint.map(function (i) {
      return i.file + ":" + i.line + ":" + i.col + ": " +
        i.severity + ": " + i.code + " " + i.message;
    }).join("\n") + (state.lint.length ? "\n" : "");
  }
  function parentDirs(rel) {
    var dirs = ["/work", "/aledger"], cur = "/work";
    rel.split("/").slice(0, -1).forEach(function (part) {
      cur += "/" + part; dirs.push(cur);
    });
    return dirs;
  }
  function showFallback(why) {
    state.engine = "fallback";
    document.getElementById("journal-vim").hidden = true;
    document.getElementById("journal-fallback").hidden = false;
    btn.textContent = "Try vim.wasm";
    if (why) J.banner("Built-in editor active: " + why +
      ". Tree, Problems, save and re-lint all work here.", true);
    J.editor.focus();
  }
  function focusVim() {
    document.getElementById("vim-input").focus();
  }
  function showVim() {
    state.engine = "vim";
    document.getElementById("journal-vim").hidden = false;
    document.getElementById("journal-fallback").hidden = true;
    btn.textContent = "Built-in editor";
    focusVim();
  }
  function start() {
    var why = reason();
    if (why && window.matchMedia("(max-width: 720px)").matches
        && typeof SharedArrayBuffer !== "undefined") {
      /* Phone: user explicitly asked; still try. */
      why = "";
    }
    if (why) { showFallback(why); return; }
    if (started) { showVim(); return; }
    btn.disabled = true;
    btn.textContent = "Loading vim.wasm…";
    var base = boot.vimWasm.proxyBase;
    var vimrcUrl = "/journal/vimrc" +
      (state.readonly || state.archived ? "?readonly=1" : "");
    Promise.all([
      import(base + "/vimwasm.js"),
      fetch(vimrcUrl).then(function (r) {
        if (!r.ok) throw new Error("vimrc " + r.status);
        return r.text();
      })
    ]).then(function (parts) {
      var mod = parts[0], vimrc = parts[1];
      if (mod.checkBrowserCompatibility) {
        var err = mod.checkBrowserCompatibility();
        if (err) throw new Error(err);
      }
      var files = {
        "/.vim/vimrc": vimrc,
        "/aledger/tree.txt":
          flatten(state.tree, []).join("\n") + "\n",
        "/aledger/quickfix.txt": quickfixText()
      };
      var dirs = parentDirs(state.path || "main.journal");
      var cmdArgs = [];
      if (state.path) {
        files["/work/" + state.path] = J.editor.getText();
        cmdArgs.push("/work/" + state.path);
        var first = state.lint.find(function (i) {
          return i.file === state.path &&
            i.severity === "error"; });
        if (first) cmdArgs.push("+" + first.line);
      } else {
        cmdArgs.push("/aledger/tree.txt");
      }
      vim = new mod.VimWasm({
        canvas: document.getElementById("vim-canvas"),
        input: document.getElementById("vim-input"),
        workerScriptPath: base + "/vim.js"
      });
      if ("onError" in vim) vim.onError = function (e) {
        showFallback("vim.wasm error: " + e);
      };
      if ("onVimExit" in vim) vim.onVimExit = function () {
        started = false; showFallback("vim exited");
      };
      vim.start({cmdArgs: cmdArgs, dirs: dirs, files: files});
      started = true;
      showVim();
      J.banner("vim.wasm " + boot.vimWasm.version +
        " (Vim licence, pinned CDN via same-origin proxy). " +
        ":w saves through the API with backup + re-lint.", true);
    }).catch(function (e) {
      showFallback("vim.wasm unavailable (" +
        (e && e.message ? e.message : e) +
        ") — offline, CDN blocked, or unsupported browser");
    }).then(function () { btn.disabled = false; });
  }
  window.aledgerVimSave = function (path, text) {
    J.saveText(path, text);
  };
  window.aledgerVimFetch = function (path) {
    return J.api("GET", "/api/files/read?path=" +
      encodeURIComponent(path)).then(function (d) {
        return {text: d.text};
      }).catch(function () { return {}; });
  };
  window.hlJournalVim = {
    open: function (path, text, line) {
      if (!started || !vim || !vim.cmdline) return;
      var rel = path.replace(/'/g, "''");
      vim.cmdline("call AledgerEdit('" + rel + "', " +
        (line || 0) + ")");
      focusVim();
    },
    write: function () {
      if (vim && vim.cmdline) vim.cmdline("write");
    }
  };
  /* Capture phase, preventDefault only: the event continues
     to vim.wasm's own keydown handler untouched. */
  document.addEventListener("keydown", function (ev) {
    var core = window.hlJournalCore;
    if (!core) return;
    var focused = core.isEditorTarget(document.activeElement);
    if (core.shouldCaptureCtrl(ev, focused))
      ev.preventDefault();
  }, true);
  document.getElementById("journal-vim")
    .addEventListener("pointerdown", function () {
      if (state.engine === "vim") focusVim();
    });
  btn.addEventListener("click", function () {
    if (state.engine === "vim") {
      showFallback("");
      if (state.path) J.openFile(state.path, 0, 1);
    } else start();
  });
  document.addEventListener("journal-ready", function () {
    var why = reason();
    if (why) showFallback(why);
    else start();
  });
})();
