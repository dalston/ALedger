/* Files Editor shell: file tree + quickfix + save/lint.
   Editor engines: vim.wasm (journal-vim.js) when available,
   else the built-in fallback (journal-editor.js). Lint runs
   on open, on save, and on demand (Re-lint). Saving a broken
   file is allowed: backup + re-lint + warning banner. */
(function () {
  "use strict";
  var boot = JSON.parse(
    document.getElementById("journal-boot").textContent);
  var org = boot.organization;
  var editor = window.hlJournalEditor;
  var state = {path: "", lint: [], tree: [], dirty: false,
    readonly: false, archived: false, engine: "fallback",
    vimReason: ""};
  var $ = function (id) { return document.getElementById(id); };

  function banner(msg, warn) {
    var b = $("journal-banner");
    if (!msg) { b.hidden = true; return; }
    b.textContent = msg;
    b.className = "journal-banner" + (warn ? " warn" : "");
    b.hidden = false;
  }
  function api(method, path, body) {
    var sep = path.indexOf("?") < 0 ? "?" : "&";
    return fetch(path + sep + "organization=" +
        encodeURIComponent(org), {
      method: method,
      headers: {"Content-Type": "application/json"},
      body: body ? JSON.stringify(body) : undefined
    }).then(function (r) {
      return r.json().catch(function () { return {}; })
        .then(function (data) {
          if (!r.ok) throw new Error(
            (data.code || r.status) + ": " +
            (data.message || "request failed") +
            (data.hint ? " (" + data.hint + ")" : ""));
          return data;
        });
    });
  }
  function errorsFor(path) {
    return state.lint.filter(function (i) {
      return i.file === path && i.severity === "error";
    }).length;
  }
  function warningsFor(path) {
    return state.lint.filter(function (i) {
      return i.file === path && i.severity !== "error";
    }).length;
  }
  function renderTree(nodes, container) {
    container.innerHTML = "";
    (nodes || []).forEach(function (n) {
      if (n.kind === "dir") {
        var wrap = document.createElement("div");
        var btn = document.createElement("button");
        btn.type = "button"; btn.className = "jt-dir";
        btn.setAttribute("role", "treeitem");
        btn.setAttribute("aria-expanded", "true");
        btn.textContent = "▾ " + n.name + "/";
        var kids = document.createElement("div");
        kids.className = "jt-children";
        btn.addEventListener("click", function () {
          var open = kids.hidden;
          kids.hidden = !open;
          btn.setAttribute("aria-expanded", String(open));
          btn.textContent = (open ? "▾ " : "▸ ") + n.name + "/";
        });
        renderTree(n.children, kids);
        wrap.appendChild(btn); wrap.appendChild(kids);
        container.appendChild(wrap);
        return;
      }
      var row = document.createElement("button");
      row.type = "button";
      row.className = "jt-file" +
        (n.relpath === state.path ? " active" : "") +
        (n.locked || n.binary ? " jt-locked" : "");
      row.setAttribute("role", "treeitem");
      row.title = n.relpath;
      var label = document.createElement("span");
      label.textContent = (n.locked ? "🔒 " :
        n.binary ? "▦ " : "") + n.name;
      row.appendChild(label);
      if (n.readonly) {
        var tag = document.createElement("span");
        tag.className = "jt-tag"; tag.textContent = "read-only";
        row.appendChild(tag);
      }
      var errs = errorsFor(n.relpath);
      var warns = warningsFor(n.relpath);
      if (errs || warns) {
        var badge = document.createElement("span");
        badge.className = "jt-badge" + (errs ? "" : " warn");
        badge.textContent = errs || warns;
        badge.title = errs + " errors, " + warns + " warnings";
        row.appendChild(badge);
      }
      row.disabled = !!(n.locked || n.binary);
      row.addEventListener("click", function () {
        openFile(n.relpath, 0, 1);
        $("journal-tree").classList.remove("open");
      });
      container.appendChild(row);
    });
  }
  function renderQuickfix() {
    var panel = $("journal-quickfix");
    var body = $("journal-qf-body");
    var items = state.lint;
    $("journal-qf-count").textContent = items.length;
    panel.hidden = !items.length ||
      $("journal-qf-toggle").getAttribute("aria-expanded") ===
        "false";
    var errs = items.filter(function (i) {
      return i.severity === "error"; }).length;
    $("journal-qf-summary").textContent = items.length
      ? errs + " errors · " + (items.length - errs) +
        " warnings — click or Enter jumps to the line"
      : "";
    body.innerHTML = "";
    items.forEach(function (it) {
      var row = document.createElement("button");
      row.type = "button"; row.className = "qf-row";
      row.setAttribute("role", "option");
      row.innerHTML = "";
      var sev = document.createElement("span");
      sev.className = "qf-sev-" + it.severity;
      sev.textContent = it.severity;
      var loc = document.createElement("span");
      loc.className = "qf-loc";
      loc.textContent = it.file + ":" + it.line + ":" + it.col;
      var msg = document.createElement("span");
      msg.textContent = it.code + " " + it.message +
        (it.hint ? " — " + it.hint : "");
      row.appendChild(sev); row.appendChild(loc);
      row.appendChild(msg);
      row.addEventListener("click", function () {
        openFile(it.file, it.line, it.col);
      });
      body.appendChild(row);
    });
    if (state.path)
      editor.setErrorLines(items, state.path);
  }
  function setLint(items) {
    state.lint = items || [];
    renderQuickfix();
    renderTree(state.tree, $("journal-tree-body"));
  }
  function applyReadonly() {
    var ro = state.readonly || state.archived;
    editor.setReadonly(ro);
    $("journal-save").disabled = ro;
    $("journal-readonly").checked = state.readonly;
  }
  function openFile(path, line, col) {
    if (!path) return Promise.resolve();
    if (state.dirty && path !== state.path &&
        !window.confirm("Discard unsaved changes to " +
          state.path + "?")) return Promise.resolve();
    return api("GET", "/api/files/read?path=" +
        encodeURIComponent(path)).then(function (data) {
      state.path = data.relpath;
      state.archived = !!data.readonly;
      state.dirty = false;
      $("journal-path").textContent = data.relpath +
        (state.archived ? " (archived, read-only)" : "");
      editor.setText(data.text, data.relpath);
      applyReadonly();
      if (data.lint) {
        var others = state.lint.filter(function (i) {
          return i.file !== data.relpath; });
        setLint(others.concat(data.lint));
      }
      if (state.engine === "vim" && window.hlJournalVim)
        window.hlJournalVim.open(data.relpath, data.text,
          line, col);
      else if (line) editor.gotoLine(line, col);
      else editor.focus();
      var errs = errorsFor(data.relpath);
      banner(errs ? errs + " lint error(s) in " +
        data.relpath + " — see Problems below. Saving is " +
        "allowed; errors stay visible until fixed." : "",
        true);
    }).catch(function (e) { banner(e.message); });
  }
  function saveText(path, text) {
    if (state.readonly || state.archived) {
      banner("Read-only: turn off Read-Only (archived " +
        "organizations stay read-only) to save.", true);
      return Promise.resolve();
    }
    return api("POST", "/api/files/write",
        {path: path, text: text}).then(function (data) {
      state.dirty = false;
      /* Date order auto-fixed on save: refresh the buffer
         with what was written (vim.wasm buffer cannot be
         reloaded in place; banner says to reopen). */
      var reordered = (data.reordered || 0) +
        (data.undated_moved || 0);
      if (reordered && data.text != null &&
          data.text !== text && state.engine !== "vim")
        editor.setText(data.text, path);
      return api("GET", "/api/lint").then(function (all) {
        setLint(all.lint);
        var errs = (data.lint || []).filter(function (i) {
          return i.severity === "error"; }).length;
        var note = reordered
          ? " Reordered " + reordered +
            " transaction(s) into date order" +
            (state.engine === "vim"
              ? " — reopen the file to see the new order."
              : ".")
          : "";
        banner((errs
          ? "Saved with " + errs + " lint error(s) still " +
            "present (backup: " + (data.backup || "none") +
            "). Fix them in Problems below."
          : "Saved" + (data.backup
              ? " (backup: " + data.backup + ")" : "") +
            " — lint clean for this file.") + note, !!errs);
      });
    }).catch(function (e) { banner("Save failed: " +
      e.message); });
  }
  function save() {
    if (!state.path) { banner("No file open.", true); return; }
    if (state.engine === "vim" && window.hlJournalVim)
      window.hlJournalVim.write();
    else saveText(state.path, editor.getText());
  }
  function relint() {
    return api("GET", "/api/lint").then(function (data) {
      setLint(data.lint);
      banner(data.lint.length
        ? data.lint.length + " lint problem(s) found."
        : "Lint clean.", !!data.lint.length);
    }).catch(function (e) { banner(e.message); });
  }
  editor.onSave = save;
  editor.onChange = function () { state.dirty = true; };
  $("journal-save").addEventListener("click", save);
  $("journal-relint").addEventListener("click", relint);
  $("journal-readonly").addEventListener("change", function (e) {
    state.readonly = e.target.checked;
    applyReadonly();
  });
  $("journal-qf-toggle").addEventListener("click", function () {
    var btn = $("journal-qf-toggle");
    var open = btn.getAttribute("aria-expanded") !== "true";
    btn.setAttribute("aria-expanded", String(open));
    renderQuickfix();
  });
  $("journal-tree-toggle").addEventListener("click", function () {
    var tree = $("journal-tree");
    var open = !tree.classList.contains("open");
    tree.classList.toggle("open", open);
    $("journal-tree-toggle").setAttribute(
      "aria-expanded", String(open));
  });
  document.querySelector("#journal-tree .drawer-close")
    .addEventListener("click", function () {
      $("journal-tree").classList.remove("open");
    });
  var themeBtn = $("theme-toggle");
  if (themeBtn) themeBtn.addEventListener("click", function () {
    var themes = ["dark", "light", "forest"];
    var next = themes[(themes.indexOf(
      window.__hlTheme || "dark") + 1) % themes.length];
    themes.forEach(function (t) {
      document.documentElement.classList.remove(t); });
    if (next !== "dark")
      document.documentElement.classList.add(next);
    window.__hlTheme = next;
    try {
      localStorage.setItem("hl-theme", next);
      localStorage.setItem("aledger-theme", next);
    } catch (e) {}
  });
  var navToggle = $("nav-toggle");
  if (navToggle) navToggle.addEventListener("click", function () {
    var nav = $("primary-nav");
    var open = nav.classList.toggle("open");
    navToggle.setAttribute("aria-expanded", String(open));
  });
  window.addEventListener("beforeunload", function (e) {
    if (state.dirty) e.preventDefault();
  });

  window.hlJournal = {boot: boot, state: state, api: api,
    openFile: openFile, saveText: saveText, setLint: setLint,
    banner: banner, editor: editor};

  api("GET", "/api/files/tree").then(function (data) {
    state.tree = data.tree || [];
    setLint(data.lint || []);
    var firstError = (data.lint || []).find(function (i) {
      return i.severity === "error"; }) ||
      (data.lint || [])[0];
    if (boot.initialPath)
      return openFile(boot.initialPath, boot.initialLine, 1);
    if (firstError)
      return openFile(firstError.file, firstError.line,
        firstError.col);
    banner("Lint clean. Pick a file to edit.", true);
  }).catch(function (e) { banner(e.message); })
    .then(function () {
      document.dispatchEvent(new CustomEvent("journal-ready"));
    });
})();
