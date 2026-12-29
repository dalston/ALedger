/* ALedger transaction-line action icons: hovertext tooltip
   (hover AND keyboard focus, viewport-clamped), delete
   confirmation dialog, E/T/Delete shortcuts on the
   highlighted row, Alt+Shift+Delete = delete with no prompt.
   Action logic stays server-side (entry.logic via API). */
(function () {
  "use strict";
  var A = window.hlApp, K = window.hlKeys;
  var ICONS = {
    ai: '<svg class="action-icon" viewBox="0 0 24 24" fill="none" ' +
      'stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
      'stroke-linejoin="round" aria-hidden="true" focusable="false">' +
      '<path d="M11 3l1.7 4.8L17.5 9.5l-4.8 1.7L11 16l-1.7-4.8' +
      'L4.5 9.5l4.8-1.7Z"/><path d="M18.5 14.5l.8 2.2 2.2.8-2.2.8' +
      '-.8 2.2-.8-2.2-2.2-.8 2.2-.8Z"/></svg>',
    check: '<svg class="action-icon" viewBox="0 0 24 24" fill="none" ' +
      'stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
      'stroke-linejoin="round" aria-hidden="true" focusable="false">' +
      '<path d="M4 12.5 9.5 18 20 6.5"/></svg>',
    x: '<svg class="action-icon" viewBox="0 0 24 24" fill="none" ' +
      'stroke="currentColor" stroke-width="2" stroke-linecap="round" ' +
      'aria-hidden="true" focusable="false">' +
      '<path d="M5 5l14 14M19 5L5 19"/></svg>'};
  /* Turn a text button into an icon button with hovertext.
     Used by Import/Rules/uncategorized AI Suggestion etc. */
  function iconify(btn, icon, tip) {
    btn.classList.add("icon-btn");
    btn.innerHTML = ICONS[icon] || "";
    btn.setAttribute("data-tip", tip);
    btn.setAttribute("aria-label", tip);
    btn.removeAttribute("title");
    return btn;
  }
  window.hlActionIcon = iconify;

  /* --- Hovertext tooltip (hover + focus, clamped) --- */
  var tip = document.createElement("div");
  tip.id = "action-tip"; tip.setAttribute("role", "tooltip");
  document.body.appendChild(tip);
  function showTip(el) {
    var text = el.getAttribute("data-tip");
    if (!text) return;
    tip.textContent = text;
    tip.classList.add("show");
    var r = el.getBoundingClientRect();
    var x = Math.max(8, Math.min(r.left + r.width / 2 -
      tip.offsetWidth / 2, window.innerWidth - tip.offsetWidth - 8));
    var y = r.top - tip.offsetHeight - 8;
    if (y < 8) y = r.bottom + 8;  /* flip below near top edge */
    tip.style.left = x + "px"; tip.style.top = y + "px";
  }
  function hideTip() { tip.classList.remove("show"); }
  document.addEventListener("mouseover", function (ev) {
    var el = ev.target.closest && ev.target.closest("[data-tip]");
    if (el) showTip(el); else hideTip();
  });
  document.addEventListener("focusin", function (ev) {
    var el = ev.target.closest && ev.target.closest("[data-tip]");
    if (el) showTip(el);
  });
  document.addEventListener("focusout", hideTip);
  document.addEventListener("scroll", hideTip, true);
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") hideTip();
  });
  /* Touch long-press: same hovertext (notes especially). */
  var pressTimer = null;
  document.addEventListener("touchstart", function (ev) {
    var el = ev.target.closest && ev.target.closest("[data-tip]");
    if (!el) return;
    pressTimer = setTimeout(function () { showTip(el); }, 500);
  }, {passive: true});
  ["touchend", "touchmove", "touchcancel"].forEach(function (n) {
    document.addEventListener(n, function () {
      clearTimeout(pressTimer);
      setTimeout(hideTip, 1200);
    }, {passive: true});
  });

  /* --- Delete confirmation (Cancel default-focused) --- */
  function confirmDelete(what) {
    return new Promise(function (resolve) {
      var dlg = document.createElement("dialog");
      dlg.id = "delete-dialog";
      dlg.setAttribute("aria-labelledby", "delete-dialog-title");
      var h = document.createElement("h3");
      h.id = "delete-dialog-title"; h.textContent = "Delete?";
      var p = document.createElement("p");
      p.className = "delete-what"; p.textContent = what;
      var btns = document.createElement("div");
      btns.className = "delete-btns";
      var cancel = document.createElement("button");
      cancel.type = "button"; cancel.textContent = "Cancel (Esc)";
      var ok = document.createElement("button");
      ok.type = "button"; ok.className = "btn-danger";
      ok.textContent = "Delete";
      btns.append(cancel, ok); dlg.append(h, p, btns);
      document.body.appendChild(dlg);
      function done(value) { dlg.close(); dlg.remove(); resolve(value); }
      cancel.addEventListener("click", function () { done(false); });
      ok.addEventListener("click", function () { done(true); });
      dlg.addEventListener("cancel", function (ev) {
        ev.preventDefault(); done(false);  /* Esc cancels */
      });
      dlg.showModal();
      cancel.focus();  /* safe default */
    });
  }
  window.hlConfirmDelete = confirmDelete;


  /* --- Note editor (N): multiline, # NOTE: lines server-side.
     Viewable in Read-Only / viewer; saving needs Editing. --- */
  function openNote(index, note, onSaved) {
    var writable = A.canWrite && A.editMode();
    var dlg = document.createElement("dialog");
    dlg.id = "note-dialog";
    dlg.setAttribute("aria-labelledby", "note-dialog-title");
    var h = document.createElement("h3");
    h.id = "note-dialog-title"; h.textContent = "Transaction note";
    var ta = document.createElement("textarea");
    ta.value = note || ""; ta.readOnly = !writable;
    ta.setAttribute("aria-label", "Transaction note");
    ta.placeholder = "Personal note…";
    var hint = document.createElement("p");
    hint.className = "note-hint";
    hint.textContent = writable ?
      "Ctrl+Enter saves · Esc cancels · stored as # NOTE: lines" :
      "Read-only — turn on Editing to change this note.";
    var btns = document.createElement("div");
    btns.className = "note-btns";
    function mk(label) { var b = document.createElement("button");
      b.type = "button"; b.textContent = label; return b; }
    var clear = mk("Clear note"), cancel = mk("Cancel (Esc)"),
        save = mk("Save note");
    if (writable) btns.append(clear);
    btns.append(cancel);
    if (writable) btns.append(save);
    dlg.append(h, ta, hint, btns);
    document.body.appendChild(dlg);
    function done() { dlg.close(); dlg.remove(); }
    function submit(value) {
      A.api("POST", "/api/entry/" + index + "/note",
        {organization: A.org, note: value}).then(function (d) {
        if (window.hlHistory && d.history)
          hlHistory.setHistory(d.history);
        A.toast(value ? "Note saved" : "Note cleared");
        done();
        if (onSaved) onSaved(value);
        else if (window.hlRefreshView) hlRefreshView();
      }).catch(function (e) { A.toast(e.message, true); });
    }
    save.addEventListener("click", function () {
      submit(ta.value); });
    clear.addEventListener("click", function () { submit(""); });
    cancel.addEventListener("click", done);
    dlg.addEventListener("cancel", function (ev) {
      ev.preventDefault(); done(); });
    ta.addEventListener("keydown", function (ev) {
      if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") {
        ev.preventDefault(); if (writable) submit(ta.value);
      }
      ev.stopPropagation();
    });
    dlg.showModal(); ta.focus();
  }
  window.hlNote = {open: openNote};
  function refreshNote(span, note) {
    span.setAttribute("data-note", note);
    var btn = span.querySelector("[data-action=note]");
    if (btn) {
      btn.classList.toggle("has-note", !!note);
      btn.setAttribute("data-tip", note || "Add note (N)");
      btn.setAttribute("aria-label",
        note ? "Note (N): " + note : "Add note (N)");
    }
    var row = span.closest("tr, .mini-txn, .assign-row");
    var desc = row && row.querySelector(
      "td[data-tip], .mini-desc, .assign-row-desc");
    if (desc) {
      if (note) desc.setAttribute("data-tip", note);
      else desc.removeAttribute("data-tip");
    }
  }
  /* --- Transaction row actions --- */
  function describe(span) {
    var bits = [span.getAttribute("data-date"),
      span.getAttribute("data-description"),
      span.getAttribute("data-amount")].filter(Boolean);
    return "Delete transaction " + bits.join(" · ") +
      "? Undo is available afterwards (Undo last entry).";
  }
  function runAction(span, action, bypass) {
    var index = span.getAttribute("data-index");
    if (action === "note") {
      openNote(index, span.getAttribute("data-note") || "",
        function (value) { refreshNote(span, value); });
      return;
    }
    if (!A.canWrite) { A.toast("Read-only: viewer role", true); return; }
    if (!A.editMode()) { A.toast("Turn on Edit mode first", true); return; }
    if (action === "delete" || action === "delete-bypass") {
      var go = function () {
        A.mutate("DELETE", "/api/entry/" + index,
          {organization: A.org}); };
      if (bypass || action === "delete-bypass") { go(); return; }
      confirmDelete(describe(span)).then(function (yes) {
        if (yes) go(); });
      return;
    }
    if (action === "tag") {
      var tag = prompt("Tag to add (prefix - to remove):");
      if (!tag) return;
      var remove = tag.charAt(0) === "-";
      A.mutate("POST", "/api/entry/" + index + "/tags",
        {organization: A.org, tag: remove ? tag.slice(1) : tag,
         action: remove ? "remove" : "add"});
      return;
    }
    if (action === "ai") {
      /* Ask AI: if this row is part of a multi-selection,
         EVERY selected entry is determined individually
         (never one account forced on all); otherwise this
         entry alone, as before. Progress/Cancel/summary in
         the status bar (ai-assign.js); one Undo per batch. */
      var selected = Array.prototype.slice.call(
        document.querySelectorAll(".txn-select:checked"))
        .map(function (b) { return parseInt(b.value, 10); })
        .filter(function (n) { return !isNaN(n); });
      var mine = parseInt(index, 10);
      var indexes = selected.length > 1 &&
        selected.indexOf(mine) >= 0 ? selected : [mine];
      var descs = {};
      document.querySelectorAll(".txn-select:checked")
        .forEach(function (b) {
          var cell = b.closest("tr") &&
            b.closest("tr").querySelector(
              ".txn-desc, td:nth-child(3)");
          descs[b.value] = cell ?
            cell.textContent.trim() : ""; });
      if (!descs[mine])
        descs[mine] = span.getAttribute("data-description") || "";
      var run = window.hlAiAssign ?
        hlAiAssign.run(indexes) :
        Promise.reject(new Error("AI runner unavailable"));
      run.then(function (d) {
        if (window.hlAiAssign)
          hlAiAssign.renderProposals(
            document.getElementById("bulk-ai-proposal"),
            d.proposals || [], descs, null);
        if (!(d.assigned || []).length) return;
        var refresh = window.hlRefreshView;
        if (refresh) refresh().then(function () {
          if (window.hlBulkEdit)
            hlBulkEdit.flashChanged(d.changed_indexes || []);
        }).catch(function () { location.reload(); });
        else location.reload();
      }).catch(function () {});
      return;
    }
    if (action === "edit") {
      /* Inline row editing, never a dialog (txn-edit.js). */
      if (window.hlTxnEdit) window.hlTxnEdit.start(span);
    }
  }
  /* Delegated: rows cloned into the right panel after load
     (calendar day select) get working icons too. */
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest &&
      ev.target.closest(".txn-actions [data-action]");
    if (!btn || btn.disabled) return;
    runAction(btn.closest(".txn-actions"),
      btn.getAttribute("data-action"), false);
  });

  /* Touch/click selection reveals the action tray: tapping a
     transaction row (table or right-panel mini-row) opens
     its tray exclusively; tapping elsewhere or Esc closes.
     Hover, keyboard cursor, and focus-within reveal via CSS
     (actions.css); this covers touch, where hover/focus on
     a row div is unreliable. Icon taps keep the tray open. */
  function closeTrays(except) {
    document.querySelectorAll(".tray-open").forEach(function (r) {
      if (r !== except) r.classList.remove("tray-open");
    });
  }
  document.addEventListener("click", function (ev) {
    if (!ev.target.closest) return;
    if (ev.target.closest(".txn-actions")) return;
    var row = ev.target.closest(
      "#txn-table tbody tr, .mini-txn");
    if (row && row.querySelector(".txn-actions") &&
        !ev.target.closest("a,button,input,textarea,select")) {
      closeTrays(row);
      row.classList.add("tray-open");
    } else if (!row) {
      closeTrays(null);
    }
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") closeTrays(null);
  });

  /* Shortcuts on the highlighted/focused transaction row.
     Never while typing; Alt+Shift+Delete is the only bypass. */
  document.addEventListener("keydown", function (ev) {
    if (!K || K.isTyping(ev.target)) return;
    var action = K.txnActionKey(ev);
    if (!action) return;
    var row = document.querySelector("#txn-table tr.cursor") ||
      (ev.target.closest && ev.target.closest("tr, .mini-txn"));
    var span = row && row.querySelector(".txn-actions");
    if (!span) return;  /* no transaction row: key keeps old job */
    if (ev.target.closest &&
        ev.target.closest("a,button,input,textarea,select") &&
        !ev.target.closest(".txn-actions")) return;
    ev.preventDefault();
    runAction(span, action, action === "delete-bypass");
  });
})();
