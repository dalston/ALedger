/* Import duplicate-conflict chooser — popup dialog cards.
   Options: 1 existing, 2 new replaces, 3 modify values then
   replace, 4 not a duplicate (add new). Exact duplicates are
   auto-skipped server-side and never reach this dialog.
   Keys: 1-4, j/k/arrows, gg/G, PgUp/PgDn, Ctrl+U/D,
   Home/End, h/l/Tab, Enter (modified fields too), Esc.
   Choosing advances focus/scroll to the next unresolved card,
   showing the card after it too when there is room. */
(function () { "use strict";
  var dialog = document.getElementById("import-conflict-dialog");
  var confirmBtn = document.getElementById("import-confirm-btn");
  if (!dialog || !confirmBtn || dialog.getAttribute("data-wired")) return;
  dialog.setAttribute("data-wired", "1");
  var cardsBox = document.getElementById("import-conflict-cards");
  var progress = document.getElementById("import-conflict-progress");
  var summary = document.getElementById("import-conflict-summary");
  var confirmChoices = document.getElementById("import-conflict-confirm");
  var openBtn = document.getElementById("import-conflicts-btn");
  var state = {preview: null, conflicts: [], resolutions: {},
               cursor: 0, bypass: false, armed: null, pendingG: 0};
  function $(id) { return document.getElementById(id); }
  var R = window.ALConflictRender || {};
  var el = R.el;
  function appState() { return window.ALImportState || {}; }
  function includedConflicts() {
    var preview = appState().preview;
    if (!preview) return [];
    var rows = {};
    preview.rows.forEach(function (r) { rows[r.index] = r; });
    return (preview.conflicts || []).filter(function (c) {
      var row = rows[c.index];
      return row && row.include && !row.duplicate; })
      .map(function (c) { /* account edits in the table win */
        var row = rows[c.index];
        if (row.account && row.account !== c["new"].account) {
          c = JSON.parse(JSON.stringify(c));
          c["new"].account = row.account;
          c["new"].accounts = [row.account];
          if (c["new"].flow) {
            c["new"].flow.destination = row.account;
            c["new"].flow.destination_label = row.account; }
          if (!state.resolutions[c.index] ||
              !state.resolutions[c.index].modified) {
            c.modified.account = row.account;
            c.modified.accounts = [row.account]; } }
        return c; }); }
  function syncPreview() {
    var preview = appState().preview;
    if (preview !== state.preview) {
      state.preview = preview; state.resolutions = {};
      state.cursor = 0; state.armed = null; }
    state.conflicts = includedConflicts();
    return state.conflicts; }
  function unresolved() { return state.conflicts.filter(
    function (c) { return !state.resolutions[c.index]; }); }
  function paint() {
    var total = state.conflicts.length;
    var done = total - unresolved().length;
    progress.textContent = done + " of " + total +
      " resolved · " + (total - done) + " remaining";
    var counts = {1: 0, 2: 0, 3: 0, 4: 0};
    Object.keys(state.resolutions).forEach(function (k) {
      counts[state.resolutions[k].choice]++; });
    summary.textContent = total && !unresolved().length ?
      "Final summary: " + counts[1] + " kept existing · " +
      counts[2] + " replaced · " + counts[3] + " modified · " +
      counts[4] + " added as new. Confirm to write the import, " +
      "or Cancel to write nothing." :
      "Choose 1–4 on every card, then confirm. Cancel writes " +
      "nothing.";
    confirmChoices.disabled = !total || !!unresolved().length;
    cardsBox.querySelectorAll(".conflict-card")
      .forEach(function (cardEl, i) {
        var conflict = state.conflicts[i];
        var chosen = state.resolutions[conflict.index];
        cardEl.classList.toggle("resolved", !!chosen);
        cardEl.classList.toggle("cursor", i === state.cursor);
        var badge = cardEl.querySelector(".conflict-chosen");
        if (badge) badge.textContent = chosen ?
          "Chosen: " + chosen.choice : "Needs a choice";
        cardEl.querySelectorAll(".conflict-option")
          .forEach(function (opt) {
            var on = chosen && String(chosen.choice) ===
              opt.getAttribute("data-choice");
            opt.classList.toggle("chosen", !!on);
            var btn = opt.querySelector(".conflict-option-btn");
            if (btn) btn.setAttribute("aria-pressed",
                                      on ? "true" : "false"); }); });
    ["existing", "replace"].forEach(function (kind) {
      var btn = $("import-conflict-all-" + kind);
      var left = unresolved().length;
      btn.disabled = !left;
      btn.textContent = state.armed === kind ?
        "Confirm: use " + (kind === "existing" ? "existing" :
          "new (replace)") + " for " + left + " remaining?" :
        "Use " + (kind === "existing" ? "existing" :
          "new (replace)") + " for all remaining" +
        (left ? " (" + left + ")" : ""); }); }
  function focusCard(i, option) {
    state.cursor = Math.max(0, Math.min(
      state.conflicts.length - 1, i));
    var cards = cardsBox.querySelectorAll(".conflict-card");
    var card = cards[state.cursor];
    if (!card) return;
    paint();
    var target = option ? card.querySelector(
      '.conflict-option[data-choice="' + option +
      '"] .conflict-option-btn') : card;
    (target || card).focus({preventScroll: true});
    /* Scroll the focused card into view, plus the next card
       when both fit in the scrollport. */
    var next = cards[state.cursor + 1];
    var top = card.offsetTop - cardsBox.offsetTop;
    var bottom = (next ? next.offsetTop + next.offsetHeight :
      card.offsetTop + card.offsetHeight) - cardsBox.offsetTop;
    if (bottom - top <= cardsBox.clientHeight)
      cardsBox.scrollTop = Math.min(cardsBox.scrollTop, top);
    if (top < cardsBox.scrollTop ||
        card.offsetTop + card.offsetHeight - cardsBox.offsetTop >
          cardsBox.scrollTop + cardsBox.clientHeight)
      card.scrollIntoView({block: "nearest"});
    else if (next && bottom >
             cardsBox.scrollTop + cardsBox.clientHeight &&
             bottom - top <= cardsBox.clientHeight)
      cardsBox.scrollTop = bottom - cardsBox.clientHeight; }
  function advance() {
    var next = state.conflicts.findIndex(function (c, i) {
      return i > state.cursor && !state.resolutions[c.index]; });
    if (next < 0) next = state.conflicts.findIndex(
      function (c) { return !state.resolutions[c.index]; });
    if (next >= 0) focusCard(next);
    else { paint(); confirmChoices.focus(); } }
  function choose(conflict, choice) {
    var cardEl = cardsBox.querySelector(
      '[data-conflict-index="' + conflict.index + '"]');
    var modified = null;
    if (choice === 3) {
      modified = R.readModified(cardEl);
      if (!modified) {
        var bad = cardEl.querySelector(
          ".conflict-modified-form input");
        if (bad) bad.focus();
        return; } }
    state.resolutions[conflict.index] = {choice: choice,
                                         modified: modified};
    state.armed = null;
    state.cursor = state.conflicts.indexOf(conflict);
    paint(); advance(); }
  function build() {
    cardsBox.textContent = "";
    var list = el("datalist"); list.id = "import-conflict-accounts";
    ((appState().preview || {}).accounts || [])
      .forEach(function (account) {
        var opt = el("option"); opt.value = account;
        list.appendChild(opt); });
    cardsBox.appendChild(list);
    state.conflicts.forEach(function (conflict, i) {
      var card = el("article", "conflict-card");
      card.tabIndex = -1;
      card.setAttribute("data-conflict-index", conflict.index);
      card.setAttribute("aria-label",
        "Duplicate conflict " + (i + 1) + " of " +
        state.conflicts.length);
      var head = el("div", "conflict-card-head");
      head.append(el("h3", "", "Conflict " + (i + 1) + " of " +
        state.conflicts.length + " — row " + (conflict.index + 1)),
        el("span", "conflict-chosen", "Needs a choice"),
        el("span", "conflict-reasons",
           (conflict.reasons || []).join(" · ")));
      card.appendChild(head);
      var options = el("div", "conflict-options");
      options.append(
        R.optionCard(conflict, 1, "Keep existing — skip new row",
                     conflict.existing, choose),
        R.optionCard(conflict, 2, "New replaces existing",
                     conflict["new"], choose),
        R.modifiedCard(conflict, choose));
      card.appendChild(options);
      var add = el("button", "conflict-add-btn",
        "4 · Not a duplicate — add new transaction, " +
        "keep existing");
      add.type = "button";
      add.setAttribute("data-choice", "4");
      add.addEventListener("click", function () {
        choose(conflict, 4); });
      var addWrap = el("section", "conflict-option option-4");
      addWrap.setAttribute("data-choice", "4");
      addWrap.append(add, R.txnView(conflict["new"],
                                  conflict.diffs || {}));
      card.appendChild(addWrap);
      card.addEventListener("focusin", function () {
        state.cursor = i; paint(); });
      card.addEventListener("click", function () {
        state.cursor = i; paint(); });
      cardsBox.appendChild(card); });
    paint(); }
  function open() {
    if (!syncPreview().length) return false;
    build();
    if (!dialog.open) dialog.showModal();
    var first = state.conflicts.findIndex(function (c) {
      return !state.resolutions[c.index]; });
    focusCard(first >= 0 ? first : 0);
    return true; }
  function close() { if (dialog.open) dialog.close(); }
  function applyAll(kind) {
    if (state.armed !== kind) { state.armed = kind; paint(); return; }
    var choice = kind === "existing" ? 1 : 2;
    unresolved().forEach(function (c) {
      state.resolutions[c.index] = {choice: choice,
                                    modified: null}; });
    state.armed = null; paint(); confirmChoices.focus(); }
  $("import-conflict-all-existing").addEventListener(
    "click", function () { applyAll("existing"); });
  $("import-conflict-all-replace").addEventListener(
    "click", function () { applyAll("replace"); });
  $("import-conflict-cancel").addEventListener("click", close);
  dialog.addEventListener("cancel", function (ev) {
    ev.preventDefault(); close(); });
  confirmChoices.addEventListener("click", function () {
    if (unresolved().length) return;
    appState().conflictResolutions = state.resolutions;
    close(); state.bypass = true; confirmBtn.click(); });
  if (openBtn) openBtn.addEventListener("click", open);
  /* Intercept Confirm while conflicts are unresolved. This
     script loads before deferred import.js, so this capture
     listener runs first; bypass re-clicks through. */
  confirmBtn.addEventListener("click", function (ev) {
    if (state.bypass) { state.bypass = false; return; }
    if (syncPreview().length && unresolved().length) {
      ev.preventDefault(); ev.stopImmediatePropagation(); open(); }
    else if (state.conflicts.length)
      appState().conflictResolutions = state.resolutions; }, true);
  dialog.addEventListener("keydown", function (ev) {
    var target = ev.target;
    var editing = target.closest &&
      target.closest("input,select,textarea");
    if (editing) return; /* field handlers own Enter/Esc */
    var cardEl = target.closest &&
      target.closest(".conflict-card");
    if (cardEl) state.cursor = Array.prototype.indexOf.call(
      cardsBox.querySelectorAll(".conflict-card"), cardEl);
    var conflict = state.conflicts[state.cursor];
    var page = Math.max(1, Math.round(
      cardsBox.clientHeight / 320));
    function done() { ev.preventDefault(); ev.stopPropagation(); }
    if (ev.key === "Escape") { done(); close(); }
    else if (["1", "2", "3", "4"].indexOf(ev.key) >= 0 &&
             conflict) { done(); choose(conflict, Number(ev.key)); }
    else if (ev.key === "j" || ev.key === "ArrowDown") {
      done(); focusCard(state.cursor + 1); }
    else if (ev.key === "k" || ev.key === "ArrowUp") {
      done(); focusCard(state.cursor - 1); }
    else if (ev.key === "g") {
      done();
      if (Date.now() - state.pendingG < 600) focusCard(0);
      state.pendingG = Date.now(); }
    else if (ev.key === "G") {
      done(); focusCard(state.conflicts.length - 1); }
    else if (ev.key === "PageDown" ||
             (ev.ctrlKey && ev.key.toLowerCase() === "d")) {
      done(); focusCard(state.cursor + page); }
    else if (ev.key === "PageUp" ||
             (ev.ctrlKey && ev.key.toLowerCase() === "u")) {
      done(); focusCard(state.cursor - page); }
    else if (ev.key === "Home") { done(); focusCard(0); }
    else if (ev.key === "End") {
      done(); focusCard(state.conflicts.length - 1); }
    else if (ev.key === "Tab" && !unresolved().length) {
      done(); confirmChoices.focus(); }
    else if (ev.key === "h" || ev.key === "l" ||
             ev.key === "ArrowLeft" || ev.key === "ArrowRight" ||
             ev.key === "Tab") {
      done();
      var opts = Array.prototype.slice.call(
        (cardEl || cardsBox).querySelectorAll(
          ".conflict-option-btn,.conflict-add-btn"));
      var at = opts.indexOf(document.activeElement);
      var step = (ev.key === "h" || ev.key === "ArrowLeft" ||
        (ev.key === "Tab" && ev.shiftKey)) ? -1 : 1;
      var next = opts[(at + step + opts.length) % opts.length];
      if (next) next.focus(); }
    else if (ev.key === "Enter" && !unresolved().length &&
             target === dialog) {
      done(); confirmChoices.click(); } });
  window.ALImportConflicts = {open: open, sync: syncPreview,
    unresolved: unresolved,
    resolutions: function () { return state.resolutions; }};
})();
