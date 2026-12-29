/* Status bar (bottom, right-hand messages) + session
   undo/redo. Passive timed messages replace inline feedback
   text (the old teal-on-highlighted-row AI note was
   unreadable): theme surface + fg colours, AA contrast,
   aria-live polite, auto-expire (6s, errors 10s), queue of
   3, optional action button (e.g. subtle Undo after AI
   Auto-Assign). Undo/redo stacks live server-side
   (entry.history, survive reload); labels/depths mirror in
   sessionStorage so buttons are correct instantly and the
   state is visibly session-persistent. Ctrl+Z undo,
   Ctrl+Shift+Z / Ctrl+Y redo; u in Editing still undoes
   (txn-vim clicks #undo-btn, wired here). */
(function () {
  "use strict";
  var A = window.hlApp || {};
  var box = document.getElementById("status-messages");
  var undoBtn = document.getElementById("status-undo");
  var redoBtn = document.getElementById("status-redo");
  var KEY = "aledger-history:" + (A.org || "");
  var state = {can_undo: false, can_redo: false,
    undo_label: "", redo_label: ""};
  try {
    var saved = JSON.parse(sessionStorage.getItem(KEY) || "null");
    if (saved) state = saved;
  } catch (e) {}
  function renderButtons() {
    if (undoBtn) {
      undoBtn.disabled = !state.can_undo || !A.canWrite;
      undoBtn.title = state.can_undo ?
        "Undo " + state.undo_label + " (Ctrl+Z)" :
        "Nothing to undo (Ctrl+Z)";
      undoBtn.setAttribute("aria-label", undoBtn.title);
    }
    if (redoBtn) {
      redoBtn.disabled = !state.can_redo || !A.canWrite;
      redoBtn.title = state.can_redo ?
        "Redo " + state.redo_label + " (Ctrl+Shift+Z)" :
        "Nothing to redo (Ctrl+Shift+Z)";
      redoBtn.setAttribute("aria-label", redoBtn.title);
    }
    var legacy = document.getElementById("undo-btn");
    if (legacy) legacy.textContent = state.can_undo ?
      "Undo " + state.undo_label : "Undo last entry";
  }
  function setHistory(next) {
    if (!next) return;
    state = next;
    try { sessionStorage.setItem(KEY, JSON.stringify(state)); }
    catch (e) {}
    renderButtons();
  }
  function refreshHistory() {
    if (!A.api || !A.canWrite) { renderButtons(); return; }
    A.api("POST", "/api/entry/history",
      {organization: A.org}).then(function (d) {
        setHistory(d.history); }).catch(function () {
        renderButtons(); });
  }
  /* --- passive timed messages, right side of status bar --- */
  function statusMessage(msg, isError, opts) {
    opts = opts || {};
    var editStatus = document.getElementById("edit-status");
    if (editStatus) editStatus.textContent = msg;
    if (!box) return;
    /* opts.key: reuse one message (live progress n/m with a
       Cancel action) instead of stacking a new toast per
       update. The action handler is swapped in place. */
    var el = opts.key ? box.querySelector(
      '[data-status-key="' + opts.key + '"]') : null;
    if (el) {
      clearTimeout(el._statusTimer);
      el.classList.remove("leaving", "error");
      if (isError) el.classList.add("error");
      el.querySelector(".status-msg-text").textContent = msg;
      var old = el.querySelector(".status-msg-action");
      if (old) old.remove();
    } else {
      while (box.children.length >= 3) box.firstChild.remove();
      el = document.createElement("span");
      el.className = "status-msg" + (isError ? " error" : "");
      if (opts.key) el.setAttribute("data-status-key", opts.key);
      var text = document.createElement("span");
      text.className = "status-msg-text";
      text.textContent = msg;
      el.appendChild(text);
      box.appendChild(el);
    }
    function dismiss() {
      clearTimeout(el._statusTimer);
      el.classList.add("leaving");
      setTimeout(function () { el.remove(); }, 250);
    }
    if (opts.actionLabel && opts.onAction) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "status-msg-action";
      btn.textContent = opts.actionLabel;
      btn.addEventListener("click", function () {
        if (!opts.keepOnAction) dismiss();
        opts.onAction(); });
      el.insertBefore(btn,
        el.querySelector(".status-msg-close"));
    }
    if (el.querySelector(".status-msg-close")) {
      el._statusTimer = setTimeout(dismiss,
        opts.timeout || (isError ? 10000 : 6000));
      return dismiss;
    }
    var close = document.createElement("button");
    close.type = "button";
    close.className = "status-msg-close";
    close.textContent = "×";
    close.setAttribute("aria-label", "Dismiss message");
    close.addEventListener("click", dismiss);
    el.appendChild(close);
    el._statusTimer = setTimeout(dismiss,
      opts.timeout || (isError ? 10000 : 6000));
    return dismiss;
  }
  window.hlStatus = statusMessage;
  window.hlToast = statusMessage;
  /* --- undo / redo --- */
  function step(direction) {
    if (!A.canWrite) {
      statusMessage("Read-only: viewer role", true); return; }
    A.api("POST", "/api/entry/" + direction,
      {organization: A.org}).then(function (d) {
        setHistory(d.history);
        statusMessage((direction === "undo" ? "Undid " :
          "Redid ") + (d.label || "edit"), false, {
            actionLabel: direction === "undo" ? "Redo" : "Undo",
            onAction: function () {
              step(direction === "undo" ? "redo" : "undo"); }});
        var refresh = window.hlRefreshView;
        if (refresh) refresh().catch(function () {
          location.reload(); });
        else location.reload();
      }).catch(function (e) {
        statusMessage(e.message, true); refreshHistory(); });
  }
  function undo() { step("undo"); }
  function redo() { step("redo"); }
  if (undoBtn) undoBtn.addEventListener("click", undo);
  if (redoBtn) redoBtn.addEventListener("click", redo);
  document.addEventListener("click", function (ev) {
    if (ev.target.closest && ev.target.closest("#undo-btn")) {
      ev.preventDefault(); ev.stopPropagation(); undo();
    }
  }, true);
  document.addEventListener("keydown", function (ev) {
    if (!(ev.ctrlKey || ev.metaKey) || ev.altKey) return;
    var key = (ev.key || "").toLowerCase();
    var typing = window.hlKeys && window.hlKeys.isTyping(ev.target);
    if (key === "z" && !ev.shiftKey) {
      if (typing) return; /* field's own undo wins */
      ev.preventDefault(); undo();
    } else if ((key === "z" && ev.shiftKey) || key === "y") {
      if (typing) return;
      ev.preventDefault(); redo();
    }
  });
  document.addEventListener("aledger:content", refreshHistory);
  renderButtons();
  refreshHistory();
  window.hlHistory = {undo: undo, redo: redo,
    setHistory: setHistory, refresh: refreshHistory,
    state: function () { return state; }};
})();
