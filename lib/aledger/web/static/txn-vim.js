/* ALedger Transactions vim motions. Capture-phase keydown so handled
   keys win over interact.js (j/k/arrows/g/G) and selection.js (Space
   in visual); unhandled keys pass through. Rows queried live (via
   window.hlTxnCursor when present), so motions survive search.js
   swaps (aledger:content clears visual/pending; search keeps focus).
   Scope: #txn-table only — the Accounts sidebar, right panel,
   overlays, dialogs, and typing outside the table keep their keys;
   letter actions need focus on table/body/main, not a button/link. */ (function () {
  "use strict"; var A = window.hlApp || {}, K = window.hlKeys || {};
  var LAST_TO = "aledger-last-to-account";
  function toast(m, e) { if (A.toast) A.toast(m, e); }
  function editing() { return !!(A.editMode && A.editMode()); }
  function rows() { if (window.hlTxnCursor && window.hlTxnCursor.rows)
      return window.hlTxnCursor.rows(); return Array.prototype.slice.call(
      document.querySelectorAll("#txn-table tbody tr"));
  }
  function isTyping(el) { if (K.isTyping) return K.isTyping(el);
    var tag = (el && el.tagName || "").toLowerCase();
    return tag === "input" || tag === "textarea" || tag === "select" ||
      !!(el && el.isContentEditable);
  }
  function overlayOpen() { var help = document.getElementById("help-overlay");
    var entry = document.getElementById("entry-panel");
    return !!((help && help.classList.contains("open")) ||
      (entry && entry.classList.contains("open")) ||
      document.querySelector("dialog[open]"));
  }
  function cursorIndex(rs) { for (var i = 0; i < rs.length; i++)
      if (rs[i].classList.contains("cursor")) return i;
    if (window.hlTxnCursor && window.hlTxnCursor.getCursor() >= 0)
      return Math.min(window.hlTxnCursor.getCursor(), rs.length - 1);
    var ae = document.activeElement;
    var row = ae && ae.closest && ae.closest("#txn-table tbody tr");
    return row ? rs.indexOf(row) : -1;
  }
  /* Fallback detail mirror (interact.js showDetail is private);
     unused when hlTxnCursor.setCursor drives movement. */ function showDetail(row) {
    var body = document.getElementById("panel-txn-details-body");
    if (!body || !row) return; body.replaceChildren();
    var dl = document.createElement("dl"); dl.className = "kv";
    [["Date", "data-date"], ["Description", "data-description"],
     ["Account", "data-account"], ["Amount", "data-amount"],
     ["Journal index", "data-index"]].forEach(function (pair) {
      var dt = document.createElement("dt"); dt.textContent = pair[0];
      var dd = document.createElement("dd");
      dd.textContent = row.getAttribute(pair[1]) || ""; dl.append(dt, dd);
    }); body.appendChild(dl);
  }
  /* Checkboxes are the one selection set bulk/chart read; class/
     aria/count follow via selection.js sync when exposed. */
  function syncSelection(rs) {
    if (window.hlSelectionSync) { window.hlSelectionSync(); return; }
    var n = 0; rs.forEach(function (r) { var b = r.querySelector(".txn-select");
      var on = !!(b && b.checked); if (on) n++; r.classList.toggle("selected", on);
      r.setAttribute("aria-selected", on ? "true" : "false");
    }); var table = document.getElementById("txn-table");
    if (table) table.classList.toggle("selection-mode", n > 0);
    var count = document.getElementById("bulk-count");
    if (count) count.textContent = n + " selected";
  }
  var visual = null;  /* {anchor, snapshot:{i:bool}, toggled:{}} */
  function applyVisual(rs) { if (!visual) return; var cur = cursorIndex(rs);
    var lo = Math.min(visual.anchor, cur), hi = Math.max(visual.anchor, cur);
    rs.forEach(function (r, i) { var b = r.querySelector(".txn-select");
      var inRange = i >= lo && i <= hi; r.classList.toggle("vim-visual", inRange);
      if (b && !visual.toggled[i]) b.checked = inRange ? true : !!visual.snapshot[i];
    }); syncSelection(rs);
  }
  function endVisual() {  /* highlight off, checkboxes kept */
    visual = null; rows().forEach(function (r) { r.classList.remove("vim-visual"); });
  }
  function setCursor(rs, i, focusRow) { if (!rs.length) return -1;
    i = Math.max(0, Math.min(rs.length - 1, i));
    if (window.hlTxnCursor && window.hlTxnCursor.setCursor)
      window.hlTxnCursor.setCursor(i); else {
      rs.forEach(function (r, j) { r.classList.toggle("cursor", j === i); });
      rs[i].scrollIntoView({block: "nearest"}); showDetail(rs[i]);
    }
    if (visual) applyVisual(rs); if (focusRow) rs[i].focus({preventScroll: true});
    return i;
  }
  /* Typing target in the table blurs first: flow fields commit on
     blur via txn-edit.js (reload if changed); inline-edit fields
     lose focus, their box stays open for return. */ function moveTo(rs, i, target) {
    if (isTyping(target) && target.blur) target.blur(); return setCursor(rs, i, true);
  }
  function moveBy(rs, delta, target) { var cur = cursorIndex(rs);
    if (cur < 0) cur = delta > 0 ? -1 : rs.length;
    return moveTo(rs, cur + delta, target);
  }
  function halfPage(rs) { var wrap = document.querySelector(".table-wrap");
    var h = rs[0] && rs[0].offsetHeight;
    var visible = (wrap && h) ? Math.floor(wrap.clientHeight / h) : 20;
    return Math.max(1, Math.floor(visible / 2));
  }
  /* Autocomplete precedence: native datalist popups expose no open
     state, so track the focused list= input — once typed in (input
     event / value changed since focus) the menu is taken as open
     and arrows belong to it; picking fires change, clearing the
     flag. Custom menus (uncategorized editor, aria-expanded)
     always own their arrows. */ var menu = {el: null, dirty: false, base: ""};
  function isListInput(el) {
    return !!(el && el.getAttribute && el.getAttribute("list")); }
  document.addEventListener("focusin", function (ev) { if (isListInput(ev.target)) {
      menu.el = ev.target; menu.dirty = false; menu.base = ev.target.value;
    }
  }); document.addEventListener("input", function (ev) {
    if (isListInput(ev.target)) { menu.el = ev.target; menu.dirty = true; }
  }); document.addEventListener("change", function (ev) {
    if (menu.el === ev.target) menu.dirty = false;
  }); function menuOpen(el) {
    if (el && el.closest && el.closest(".uncat-editor,.rules-ac-wrap")) return true;
    if (el && el.getAttribute &&
        el.getAttribute("aria-expanded") === "true") return true;
    return isListInput(el) && menu.el === el && (menu.dirty || el.value !== menu.base);
  }
  /* Repeat-last-account ("."): observe commits we can see — flow-to
     blur-change, inline-edit To Enter, bulk apply click. */
  function rememberTo(value) { value = (value || "").trim(); if (!value) return;
    try { localStorage.setItem(LAST_TO, value); }
    catch (e) { /* storage unavailable: "." toasts */ }
  }
  document.addEventListener("focusout", function (ev) { var el = ev.target;
    if (el && el.classList && el.classList.contains("flow-to") &&
        el.value.trim() !== el.defaultValue) rememberTo(el.value);
  }); document.addEventListener("keydown", function (ev) { var el = ev.target;
    if (ev.key === "Enter" && el && el.classList &&
        el.classList.contains("ie-to")) rememberTo(el.value);
  }); document.addEventListener("click", function (ev) {
    if (ev.target && ev.target.id === "bulk-apply") {
      var bulk = document.getElementById("bulk-account");
      if (bulk) rememberTo(bulk.value);
    }
  }); function repeatTo(rs) {
    if (!editing()) { toast("Turn on Edit mode first", true); return; }
    var value = ""; try { value = localStorage.getItem(LAST_TO) || ""; }
    catch (e) { value = ""; }
    if (!value) { toast("No account change to repeat yet", true); return; }
    var cur = cursorIndex(rs), row = rs[cur < 0 ? 0 : cur];
    var to = row && row.querySelector(".flow-to"); if (!to || to.disabled) {
      toast("Split transaction: no To field here", true); return; }
    if (to.value.trim() === value) { toast("Already " + value); return; }
    /* Focus, set, blur: txn-edit.js focusout commit path (pair
       validation, amount, mutate) does the rest. */
    setCursor(rs, rs.indexOf(row), false); to.focus(); to.value = value; to.blur();
  }
  function accountOf(row) { var to = row.querySelector(".flow-to");
    if (to && to.value.trim()) return to.value.trim();
    var link = row.querySelector(".account-link,.uncat-cat-btn");
    return link ? link.textContent.trim() : (row.getAttribute("data-account") || "");
  }
  function pickedRows(rs) { return rs.filter(function (r) {
      var b = r.querySelector(".txn-select"); return b && b.checked; });
  }
  function yank(rs) { var picked = pickedRows(rs), cur = cursorIndex(rs);
    if (!picked.length && cur >= 0) picked = [rs[cur]]; if (!picked.length) return;
    var text = picked.map(function (r) {
      return [r.getAttribute("data-description") || "", accountOf(r)]
        .filter(Boolean).join(" · ");
    }).join("\n"); if (navigator.clipboard && navigator.clipboard.writeText)
      navigator.clipboard.writeText(text).then(function () {
        toast("Yanked: " + text.split("\n")[0]);
      }).catch(function () { toast(text); });
    else toast(text);  /* fallback: show it to copy by hand */
  }
  function deleteRows(rs) { var picked = pickedRows(rs); if (picked.length > 1) {
      /* Existing flow deletes one row; multi reuses its dialog and
         endpoint, prompt preserved, one reload at the end. */
      if (!A.canWrite) { toast("Read-only: viewer role", true); return; }
      if (!editing()) { toast("Turn on Edit mode first", true); return; }
      var ask = window.hlConfirmDelete ?
        window.hlConfirmDelete("Delete " + picked.length +
          " transactions? Undo is available afterwards " + "(Undo last entry).") :
        Promise.resolve(confirm("Delete " + picked.length + " transactions?"));
      ask.then(function (yes) { if (!yes) return; var chain = Promise.resolve();
        picked.forEach(function (r) { chain = chain.then(function () {
            return A.api("DELETE", "/api/entry/" + r.querySelector(".txn-select").value,
              {organization: A.org});
          });
        }); chain.then(function () { toast("Saved."); location.reload(); })
          .catch(function (e) { toast(e.message, true); });
      }); return;
    }
    /* Single/cursor: dispatch Delete so txn-actions.js runs its
       exact gated, prompted flow. */
    var cur = cursorIndex(rs), row = rs[cur < 0 ? 0 : cur];
    if (row) row.dispatchEvent(new KeyboardEvent("keydown",
      {key: "Delete", bubbles: true, cancelable: true}));
  }
  function focusFlow(rs, cls) { var cur = cursorIndex(rs), row = rs[cur < 0 ? 0 : cur];
    var field = row && row.querySelector(cls);
    if (!field || field.disabled) return false; setCursor(rs, rs.indexOf(row), false);
    field.focus(); field.select(); return true;
  }
  var gTimer = null;
  function clearG() { if (gTimer) { clearTimeout(gTimer); gTimer = null; } }
  document.addEventListener("aledger:content", function () {
    visual = null; clearG(); menu.el = null; menu.dirty = false;
  }); document.addEventListener("keydown", function (ev) {
    if (ev.key !== "g") clearG();
    if (ev.defaultPrevented || overlayOpen()) return; var rs = rows();
    if (!rs.length) return; var t = ev.target; if (t.closest && t.closest(
        "#sidebar,#detail,#help-overlay,#entry-panel,dialog")) return;
    var typing = isTyping(t); var inTable = !!(t.closest && t.closest("#txn-table"));
    function consume() { ev.preventDefault(); ev.stopPropagation(); }
    /* Ctrl+D/U half-page: fires while typing in the table, never in
       outside fields (search keeps its keys). */
    if (ev.ctrlKey && !ev.altKey && !ev.metaKey && (ev.key === "d" || ev.key === "u")) {
      if (typing && !inTable) return; consume(); clearG();
      moveBy(rs, (ev.key === "d" ? 1 : -1) * halfPage(rs), t); return;
    }
    if (ev.key === "Escape") { clearG(); if (visual) endVisual();
      if (typing && inTable) {
        /* Existing Esc handlers revert/blur; then land back on the
           cursor row for navigation. */ setTimeout(function () {
          var cur = cursorIndex(rows());
          if (cur >= 0 && document.activeElement === document.body)
            rows()[cur].focus({preventScroll: true});
        }, 0);
      } else if (!typing && inTable) { consume(); var cur = cursorIndex(rs);
        if (cur >= 0) rs[cur].focus({preventScroll: true});
      }
      return;
    }
    if (typing) {
      /* Arrows navigate rows from table fields (Editing From/To,
         inline edit) unless an autocomplete menu owns them.
         Shift+arrows keep period zoom; letters always type. */
      if (inTable && !ev.altKey && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey &&
          (ev.key === "ArrowDown" || ev.key === "ArrowUp")) { if (menuOpen(t)) return;
        consume(); clearG(); moveBy(rs, ev.key === "ArrowDown" ? 1 : -1, t);
      }
      return;
    }
    if (ev.altKey || ev.ctrlKey || ev.metaKey) return;
    var interactive = !!(t.closest && t.closest(
      "a,button,input,textarea,select,[contenteditable='true']"));
    var inMain = inTable || t === document.body ||
      (!interactive && !!(t.closest && t.closest("#main,#content")));
    var key = ev.key, cur, span, box; if (key !== "g") clearG();
    if (key === "j" || key === "ArrowDown") {
      if (ev.shiftKey && key === "ArrowDown") return; consume(); moveBy(rs, 1, t);
    } else if (key === "k" || key === "ArrowUp") {
      if (ev.shiftKey && key === "ArrowUp") return; consume(); moveBy(rs, -1, t);
    } else if (!inMain) { return;  /* letter actions: table/body/main only */
    } else if (key === "g") { consume(); if (gTimer) { clearG(); moveTo(rs, 0, t); }
      else gTimer = setTimeout(function () {
        gTimer = null;
        if (!isTyping(document.activeElement))
          moveTo(rows(), 0, document.body);
      }, 600);  /* lone g still tops, as before, after the wait */
    } else if (key === "G") { consume(); moveTo(rs, rs.length - 1, t);
    } else if (key === "h" || key === "l") {
      /* Editing: focus From (h) / To (l); else calendar's. */
      if (editing() && focusFlow(rs,
          key === "h" ? ".flow-from" : ".flow-to")) consume();
    } else if (key === "i" || key === "Enter") { if (interactive) return;
      if (!editing()) {
        if (key === "i") { consume(); toast("Turn on Edit mode first", true); }
        return;  /* Enter keeps select/expand in Read-Only */
      }
      consume(); if (!focusFlow(rs, ".flow-to")) { cur = cursorIndex(rs);
        span = rs[cur < 0 ? 0 : cur] &&
          rs[cur < 0 ? 0 : cur].querySelector(".txn-actions");
        if (span && window.hlTxnEdit) window.hlTxnEdit.start(span);
      }
    } else if (key === "v" || key === "V") { consume(); if (visual) endVisual(); else {
        cur = cursorIndex(rs); if (cur < 0) cur = setCursor(rs, 0, true);
        visual = {anchor: cur, snapshot: {}, toggled: {}}; rs.forEach(function (r, i) {
          var b = r.querySelector(".txn-select");
          visual.snapshot[i] = !!(b && b.checked);
        }); applyVisual(rs);
      }
    } else if (key === " " && visual && !interactive) {
      consume();  /* toggle within visual; range respects it */
      cur = cursorIndex(rs); box = cur >= 0 && rs[cur].querySelector(".txn-select");
      if (box) { box.checked = !box.checked; visual.toggled[cur] = true;
        syncSelection(rs);
      }
    } else if (key === "y") { consume(); yank(rs);
    } else if (key === "d") { consume(); deleteRows(rs);
    } else if (key === "u") {
      /* Editing: undo. Read-Only: u stays the Uncategorized toggle
         (uncategorized.js) — do not consume. */ if (!editing()) return; consume();
      var undo = document.getElementById("undo-btn"); if (undo) undo.click();
    } else if (key === ".") { consume(); repeatTo(rs); }
  }, true); window.hlTxnVim = {menuOpen: menuOpen, endVisual: endVisual};
})();
