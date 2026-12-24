/* Import page — Upload + Imports, mapping/preview/confirm/undo, AI icon (I). */
(function () { "use strict"; var root = document.getElementById("import-page"); if (!root || root.getAttribute("data-import-wired")) return;
  root.setAttribute("data-import-wired", "1"); var canWrite = root.getAttribute("data-can-write") === "1";
  var org = root.getAttribute("data-organization") || (window.hlOrg ? window.hlOrg() : ""); var MAX_BYTES = 5 * 1024 * 1024;
  var CAT_RE = /^[A-Za-z][A-Za-z0-9_-]*(:[A-Za-z0-9][A-Za-z0-9_-]*)*$/;
  var SAMPLE = "Date,Description,Amount\n2026-01-02,WALMART SUPERCENTER,-90.41\n" +
    "2026-01-03,EXAMPLE CORP PAYROLL,1000.00\n2026-01-04,UNKNOWN MERCHANT XYZ,-10.00\n";
  var state = {content: "", fileContent: "", filename: "upload.csv", sourceFile: null, preview: null, importId: null, busy: false, conflictResolutions: null}; window.ALImportState = state; var accounts = []; try { accounts = JSON.parse(document.getElementById("import-accounts").textContent);
  } catch (e) { accounts = []; } function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text; return n; } function api(path, body) {
    if (window.hlApi) return window.hlApi("POST", path, body);
    return fetch(path, {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body)}).then(function (r) { return r.json().then(function (d) {
        if (!r.ok) throw new Error((d.message || d.error) || r.status); return d; }); }); }
  function apiGet(path) { if (window.hlApi) return window.hlApi("GET", path);
    return fetch(path).then(function (r) { return r.json().then(function (d) {
      if (!r.ok) throw new Error((d.message || d.error) || r.status); return d; }); }); }
  function fail(err) { var box = $("import-error"); box.textContent = err && err.message ? err.message : String(err); box.scrollIntoView({block: "center"}); }
  function clearFail() { $("import-error").textContent = ""; } function validAccount(v) {
    return !!v && v.length <= 120 && CAT_RE.test(v) && v !== "assets:bank:checking"; }
  function pct(c) { var n = Number(c); if (!isFinite(n)) return "?"; if (n > 1) n = n / 100;
    return Math.round(Math.max(0, Math.min(1, n)) * 100); } /* Fuzzy account autocomplete; a new account is allowed. */
  function fuzzyScore(query, value) {
    if (window.hlSearch.isSpecialQuery(query)) { try {
      return window.hlSearch.matchesQuery(query, [value], []) ? 50 : -1;
      } catch (err) { return -1; } }
    var q = query.toLowerCase(), v = value.toLowerCase(), qi = 0; if (!q) return 1;
    if (v.indexOf(q) >= 0) return 100 - v.indexOf(q);
    for (var i = 0; i < v.length && qi < q.length; i++) if (v[i] === q[qi]) qi++;
    return qi === q.length ? 10 : -1; } function paintBadge(row) { if (!row.badge) return;
    row.badge.className = "import-badge" + (row.duplicate ? " dup" : row.conflict ? " conflict" :
      row.low_confidence ? " warn" : row.manual ? " manual" : "");
    row.badge.textContent = row.duplicate ? "exact duplicate — skipped" :
      row.conflict ? "possible duplicate — choose on confirm" :
      row.source + " · " + pct(row.confidence) + "%" + (row.low_confidence ? " · check me" : "");
    if (row.tr) { row.tr.classList.toggle("duplicate", !!row.duplicate);
      row.tr.classList.toggle("low-confidence", !row.duplicate && !!row.low_confidence);
      row.tr.classList.toggle("conflict", !!row.conflict);
      row.tr.classList.toggle("selected", !!row.include && !row.duplicate); row.tr.setAttribute("aria-selected",
        row.include && !row.duplicate ? "true" : "false"); } } function setAccount(row, value, source) {
    row.account = value; if (row.input) row.input.value = value; if (source) { /* human/AI-applied: no longer needs attention */
      row.source = source; row.confidence = 1; row.low_confidence = false; row.manual = true;
      if (accounts.indexOf(value) < 0 && validAccount(value)) accounts.push(value); }
    paintBadge(row); updateCounts(); } function attachAutocomplete(input, row) {
    var menu = null, active = -1, items = [], snapshot = null; function close() {
      if (menu) { menu.remove(); menu = null; } input.setAttribute("aria-expanded", "false"); }
    function choose(value) { setAccount(row, value, "manual"); close(); } function paint() {
      if (menu) Array.prototype.forEach.call(menu.children, function (n, i) {
          n.classList.toggle("active", i === active); n.setAttribute("aria-selected",
            i === active ? "true" : "false"); }); } function open() { close();
      items = accounts.map(function (c) { return {c: c, s: fuzzyScore(input.value.trim(), c)};
      }).filter(function (x) { return x.s >= 0; }) .sort(function (a, b) { return b.s - a.s; })
        .slice(0, 8).map(function (x) { return x.c; }); menu = el("div", "import-account-menu");
      menu.setAttribute("role", "listbox"); items.forEach(function (c, i) {
        var opt = el("div", "import-account-option", c); opt.setAttribute("role", "option");
        opt.addEventListener("mousedown", function (ev) { ev.preventDefault(); choose(c); });
        opt.addEventListener("mouseenter", function () { active = i; paint(); });
        menu.appendChild(opt); }); var typed = input.value.trim(); if (typed && accounts.indexOf(typed) < 0) {
        var fresh = el("div", "import-account-option import-account-new", validAccount(typed) ?
            "New account — created on import: " + typed :
            "Not a valid account (use e.g. expenses:food:groceries)");
        fresh.setAttribute("role", "option"); if (validAccount(typed))
          fresh.addEventListener("mousedown", function (ev) {
            ev.preventDefault(); choose(typed); }); menu.appendChild(fresh); }
      if (menu.childNodes.length) { input.parentNode.appendChild(menu);
        input.setAttribute("aria-expanded", "true"); }
      active = items.length ? 0 : -1; paint(); } input.setAttribute("role", "combobox");
    input.setAttribute("aria-expanded", "false"); input.setAttribute("aria-autocomplete", "list");
    input.addEventListener("focus", function () { snapshot = {account: row.account, source: row.source,
        confidence: row.confidence, low: row.low_confidence, manual: row.manual}; open(); });
    input.addEventListener("input", function () { row.account = input.value.trim();
      if (validAccount(row.account)) { row.source = "manual"; row.confidence = 1;
        row.low_confidence = false; row.manual = true; }
      paintBadge(row); open(); updateCounts(); }); input.addEventListener("blur", function () {
      setTimeout(close, 120); }); input.addEventListener("keydown", function (ev) {
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault();
        active = Math.max(0, Math.min(items.length - 1, active + (ev.key === "ArrowDown" ? 1 : -1))); paint();
      } else if (ev.key === "Enter" && items[active]) { ev.preventDefault(); choose(items[active]);
      } else if (ev.key === "Escape") { /* revert this edit */ ev.preventDefault(); close();
        if (snapshot) { row.source = snapshot.source; row.confidence = snapshot.confidence;
          row.low_confidence = snapshot.low; row.manual = snapshot.manual;
          setAccount(row, snapshot.account); } } }); } function mappingDirty() {
    if (!state.preview) return false; var cur = currentMapping(), was = state.preview.mapping || {};
    var fmt = $("import-date-format").value.trim();
    if (fmt && fmt !== (state.preview.date_format || "")) return true; return Object.keys(cur).some(function (k) {
      return (cur[k] || null) !== (was[k] || null); }); } function updateCounts() {
    if (!state.preview) return; var rows = state.preview.rows, dirty = mappingDirty();
    function n(f) { return rows.filter(f).length; }
    var dup = n(function (r) { return r.duplicate; }); var conflicts = n(function (r) { return r.conflict && r.include; }); var low = n(function (r) {
      return r.low_confidence && !r.duplicate && r.include; }); var uncat = n(function (r) {
      return r.source === "uncategorized" && !r.duplicate && r.include; });
    var invalid = n(function (r) { return !r.duplicate && r.include &&
        !validAccount(r.account); }); var toImport = n(function (r) {
      return !r.duplicate && r.include; }); rows.forEach(function (r) {
      if (r.input) r.input.setAttribute("aria-invalid",
        !r.duplicate && r.include && !validAccount(r.account) ? "true" : "false"); });
    $("import-counts").textContent = toImport + " to import · " +
      dup + " exact duplicate(s) skipped · " + (conflicts ? conflicts + " duplicate conflict(s) to resolve · " : "") + low + " need attention" +
      (uncat ? " (" + uncat + " uncategorized)" : "") +
      " · unmatched → " + (state.preview.catch_all || "expenses:uncategorized") + (state.preview.rules_default && state.preview.rules_default !== state.preview.catch_all ? " (rules-file default " + state.preview.rules_default + " ignored)" : "") +
      (invalid ? " · " + invalid + " invalid account — fix or " +
        "untick before confirming" : "") + (dirty ? " · mapping changed — re-preview first" : "");
    $("import-mapping-dirty").hidden = !dirty; $("import-confirm-btn").disabled = !canWrite || state.busy || !toImport || invalid > 0 || dirty;
    var cbtn = $("import-conflicts-btn"); if (cbtn) { cbtn.hidden = !conflicts; cbtn.disabled = !canWrite || state.busy || dirty;
      cbtn.textContent = "Resolve duplicate conflicts (" + conflicts + ")"; }
    var att = $("import-attention-only").checked, vis = rows.filter(function (r) { return !r.duplicate && (!att || r.low_confidence || r.source === "uncategorized"); }), head = $("import-select-all"); /* select-all sync: visible non-dup */
    if (head && window.hlSelectAll) hlSelectAll.sync(head, vis.length, vis.filter(function (r) { return r.include; }).length); if (head && !canWrite) head.disabled = true; } /* AI suggestion: Apply/Dismiss only, never auto-applied. */ function aiCell(row) {
    var td = el("td"); td.setAttribute("data-label", "AI"); var btn = el("button", "import-ai-btn");
    btn.type = "button"; btn.disabled = !canWrite || row.duplicate;
    if (window.hlActionIcon) hlActionIcon(btn, "ai", "AI Suggestion (I) — proposal only");
    row.aiBtn = btn;
    btn.addEventListener("click", function () { btn.disabled = true; btn.setAttribute("aria-busy", "true");
      td.querySelectorAll(".import-suggestion").forEach( function (b) { b.remove(); });
      api("/api/ai/suggest", {organization: org, allow_new: true,
        description: row.description, candidates: accounts}) .then(function (d) {
        btn.disabled = false; btn.removeAttribute("aria-busy");
        var first = d.suggestions && d.suggestions[0]; var found = d.suggestion || first || d;
        var suggestion = typeof found === "string" ? found : (found.suggestion || found.category || found.account);
        var confidence = d.confidence || (found && found.confidence);
        if (!suggestion) { fail("AI had no suggestion."); return; } var box = el("span", "import-suggestion",
          "AI suggests: " + suggestion + (confidence !== undefined ? " (" + pct(confidence) + "%)" : ""));
        var apply = el("button", ""); apply.type = "button";
        if (window.hlActionIcon) hlActionIcon(apply, "check", "Apply AI suggestion");
        apply.addEventListener("click", function () {
          setAccount(row, suggestion, "ai (applied)"); box.remove(); });
        var dismiss = el("button", ""); dismiss.type = "button";
        if (window.hlActionIcon) hlActionIcon(dismiss, "x", "Dismiss AI suggestion");
        dismiss.addEventListener("click", function () { box.remove(); });
        box.appendChild(apply); box.appendChild(dismiss); td.appendChild(box);
      }).catch(function () { btn.disabled = false; btn.removeAttribute("aria-busy");
        fail("AI unavailable: " + e.message + (e.hint ? " (" + e.hint + ")" : "") + " — pick an account manually."); }); }); td.appendChild(btn);
    return td; } function renderRows() { var tbody = $("import-rows"); tbody.textContent = "";
    var attentionOnly = $("import-attention-only").checked;
    state.preview.rows.forEach(function (row) { if (attentionOnly && (row.duplicate ||
          !(row.conflict || row.low_confidence || row.source === "uncategorized"))) return;
      var tr = el("tr"); row.tr = tr; tr.tabIndex = 0; tr.addEventListener("click", function (ev) {
        if (ev.target.closest("button,input,a,select,textarea")) return;
        document.querySelectorAll("#import-rows tr.cursor")
          .forEach(function (r) { r.classList.remove("cursor"); }); tr.classList.add("cursor");
        if ((ev.ctrlKey || ev.metaKey) && !row.duplicate && canWrite) {
          row.include = !row.include; var b = tr.querySelector(".import-include");
          if (b) b.checked = row.include; paintBadge(row); updateCounts(); } });
      tr.addEventListener("focus", function () { document.querySelectorAll("#import-rows tr.cursor")
          .forEach(function (r) { r.classList.remove("cursor"); });
        tr.classList.add("cursor"); }); tr.addEventListener("keydown", function (ev) {
        if (window.hlKeys && hlKeys.txnActionKey(ev) === "ai" && ev.target === tr && row.aiBtn && !row.aiBtn.disabled) { ev.preventDefault(); row.aiBtn.click(); return; } /* I = AI */
        /* Space toggles Include for the focused row. */ if (!window.hlKeys || !window.hlKeys.isSpaceToggle(ev) ||
            ev.target !== tr || row.duplicate || !canWrite) return;
        ev.preventDefault(); row.include = !row.include; var b = tr.querySelector(".import-include");
        if (b) b.checked = row.include; paintBadge(row); updateCounts(); });
      var inc = el("td", "check-col import-check-col"); inc.setAttribute("data-label", "Include");
      var box = el("input", "import-include"); box.type = "checkbox"; box.checked = row.include;
      box.disabled = !canWrite || row.duplicate; box.setAttribute("aria-label", "Include " + row.description);
      box.addEventListener("change", function () {
        row.include = box.checked; paintBadge(row); updateCounts(); });
      inc.appendChild(box); tr.appendChild(inc); [["Date", row.date], ["Description", row.description],
       ["Amount", row.amount]].forEach(function (pair) {
        var td = el("td", pair[0] === "Amount" ? "num" + (String(pair[1]).charAt(0) === "-" ?
            " import-neg" : "") : "", pair[1]); td.setAttribute("data-label", pair[0]);
        tr.appendChild(td); }); var catTd = el("td");
      catTd.setAttribute("data-label", "Account"); var wrap = el("div", "import-account-wrap");
      var input = el("input", "import-account"); input.value = row.account;
      input.disabled = !canWrite || row.duplicate;
      input.autocomplete = "off"; input.spellcheck = false; input.setAttribute("aria-label",
        "Account for " + row.description); row.input = input;
      wrap.appendChild(input); catTd.appendChild(wrap); tr.appendChild(catTd);
      attachAutocomplete(input, row); var src = el("td"); src.setAttribute("data-label", "Source");
      row.badge = el("span", "import-badge"); paintBadge(row);
      src.appendChild(row.badge); tr.appendChild(src); tr.appendChild(aiCell(row));
      tbody.appendChild(tr); }); updateCounts(); } function renderMapping(preview) {
    $("import-mapping").hidden = false; $("import-mapping-note").textContent =
      preview.mapping_source === "remembered" ? "Remembered your mapping for this bank — tweak if needed." :
      preview.mapping_source === "explicit" ? "Using your mapping." :
        "Columns detected automatically — check them, " + "especially date and amount.";
    document.querySelectorAll("[data-map-field]").forEach( function (sel) {
        var field = sel.getAttribute("data-map-field"); sel.textContent = "";
        var none = el("option", "", "(none)"); none.value = ""; sel.appendChild(none);
        preview.headers.forEach(function (h) { var opt = el("option", "", h); opt.value = h;
          sel.appendChild(opt); }); sel.value = preview.mapping[field] || ""; });
    $("import-date-format").value = preview.date_format || "";
    $("import-mapping-dirty").hidden = true; } function currentMapping() { var mapping = {};
    document.querySelectorAll("[data-map-field]").forEach( function (sel) {
        mapping[sel.getAttribute("data-map-field")] = sel.value || null; }); return mapping; }
  function rowKey(r) { return [r.date, r.description, r.amount].join("|"); }
  function preview(withMapping) { if (state.busy) return; clearFail();
    var pasted = $("import-paste").value; if (pasted.trim() && pasted !== state.fileContent) {
      state.content = pasted; state.filename = "pasted.csv"; state.sourceFile = null;
      $("import-file-name").textContent = "pasted CSV"; } if (!state.sourceFile && !state.content.trim()) {
      fail("Add a CSV file or paste CSV text first."); return; }
    if (!state.sourceFile && new Blob([state.content]).size > MAX_BYTES) {
      fail("CSV exceeds the 5 MB import limit."); return; }
    var body = state.sourceFile ? {organization: org, source_file: state.sourceFile}
      : {organization: org, filename: state.filename, content: state.content};
    if (withMapping) { body.mapping = currentMapping();
      var fmt = $("import-date-format").value.trim(); if (fmt) body.date_format = fmt; }
    /* Keep manual edits across a re-preview (same row identity). */ var kept = {};
    if (state.preview) state.preview.rows.forEach(function (r) {
      if (r.manual || !r.include) kept[rowKey(r)] = r; }); state.busy = true; updateCounts();
    api("/api/import/preview", body).then(function (d) { state.busy = false; state.preview = d; state.conflictResolutions = null;
      d.rows.forEach(function (r) { var old = kept[rowKey(r)]; if (old && !r.duplicate) {
          r.include = old.include; if (old.manual) { r.account = old.account;
            r.source = old.source; r.confidence = 1; r.low_confidence = false; r.manual = true; } } });
      var accts = d.accounts || d.categories; if (accts && accts.length) accounts = accts.filter(function (c) {
          return c.indexOf("assets:bank:") !== 0 && c.indexOf("equity:") !== 0; });
      $("import-empty").hidden = true; $("import-result").hidden = true;
      $("import-preview").hidden = false; renderMapping(d); renderRows();
      $("import-preview").scrollIntoView({block: "start"}); }).catch(function (e) {
      state.busy = false; updateCounts(); fail(e); }); } function confirmImport() {
    if (state.busy || !state.preview || mappingDirty()) return;
    clearFail(); state.busy = true; updateCounts(); var btn = $("import-confirm-btn");
    btn.textContent = "Importing…"; var cbody = state.sourceFile ? {organization: org, source_file: state.sourceFile} :
      {organization: org, filename: state.filename, content: state.content};
    api("/api/import/confirm", Object.assign(cbody, {mapping: currentMapping(),
      date_format: $("import-date-format").value.trim() || state.preview.date_format || null,
      rows: state.preview.rows.map(function (r) { return {index: r.index, account: r.account,
          include: r.include}; }), conflict_resolutions: state.conflictResolutions || {},
      learn_rules: $("import-learn").checked})) .then(function (d) {
      state.busy = false; btn.textContent = "Confirm import"; state.importId = d.import_id;
      $("import-preview").hidden = true; $("import-mapping").hidden = true;
      $("import-result").hidden = false; $("import-result-text").textContent =
        "Imported " + d.imported + " transaction(s); " + d.skipped_duplicates + " duplicate(s) skipped" +
        (d.conflicts ? "; conflicts: " + (d.kept_existing || 0) + " kept existing, " + (d.replaced || 0) + " replaced, " + (d.modified || 0) + " modified, " + (d.added_not_duplicate || 0) + " added as new" : "") +
        (d.excluded ? ", " + d.excluded + " excluded" : "") +
        (d.uncategorised ? ", " + d.uncategorised + " left uncategorized" : "") +
        (d.learned_rules ? "; learned " + d.learned_rules + " rule(s) as you asked" : "") +
        (d.archived_to ? "; source file moved to imported/" + d.archived_to : "") +
        ". Mapping remembered for next time."; $("import-undo-btn").disabled = !canWrite ||
        !d.undo_available; $("import-result").scrollIntoView({block: "start"});
    }).catch(function (e) { state.busy = false; btn.textContent = "Confirm import";
      updateCounts(); fail(e); }); } function readFile(file) { if (!file || !canWrite) return;
    if (file.size > MAX_BYTES) { fail("CSV exceeds the 5 MB import limit."); return; }
    state.filename = file.name || "upload.csv"; state.sourceFile = null;
    $("import-file-name").textContent = state.filename; file.text().then(function (text) {
      state.content = text; state.fileContent = text; $("import-paste").value = "";
      preview(false); }).catch(fail); }
  $("import-file").addEventListener("change", function (ev) { readFile(ev.target.files[0]); });
  var drop = $("import-drop"); ["dragover", "dragenter"].forEach(function (name) {
    drop.addEventListener(name, function (ev) { ev.preventDefault();
      if (canWrite) drop.classList.add("dragging"); }); });
  ["dragleave", "drop"].forEach(function (name) { drop.addEventListener(name, function (ev) {
      ev.preventDefault(); drop.classList.remove("dragging"); }); });
  drop.addEventListener("drop", function (ev) { var files = ev.dataTransfer.files;
    if (files.length > 1) fail("Drop one CSV at a time — using the first file.");
    readFile(files[0]); }); /* A missed drop must not navigate the browser to the file. */
  ["dragover", "drop"].forEach(function (name) { window.addEventListener(name, function (ev) {
      ev.preventDefault(); }); }); $("import-preview-btn").addEventListener("click",
    function () { preview(false); });
  $("import-sample-btn").addEventListener("click", function () { if (!canWrite) return;
    $("import-paste").value = SAMPLE; state.filename = "sample.csv"; state.content = SAMPLE; state.sourceFile = null;
    state.fileContent = SAMPLE; preview(false); }); $("import-remap-btn").addEventListener("click",
    function () { preview(true); }); document.querySelectorAll("[data-map-field]").forEach(
    function (sel) { sel.addEventListener("change", updateCounts); });
  $("import-date-format").addEventListener("input", updateCounts);
  $("import-attention-only").addEventListener("change", renderRows);
  $("import-confirm-btn").addEventListener("click", confirmImport);
  $("import-start-over").addEventListener("click", function () {
    state.preview = null; state.conflictResolutions = null; state.content = ""; state.fileContent = ""; state.importId = null; state.sourceFile = null;
    state.filename = "upload.csv"; $("import-paste").value = ""; $("import-file").value = "";
    $("import-file-name").textContent = ""; $("import-rows").textContent = "";
    $("import-counts").textContent = ""; $("import-learn").checked = false;
    $("import-attention-only").checked = false; $("import-date-format").value = ""; clearFail();
    $("import-preview").hidden = true; $("import-mapping").hidden = true;
    $("import-result").hidden = true; $("import-empty").hidden = false;
    $("import-drop").scrollIntoView({block: "start"}); });
  $("import-undo-btn").addEventListener("click", function () {
    if (!state.importId || state.busy) return; state.busy = true;
    var btn = $("import-undo-btn"); btn.disabled = true;
    api("/api/import/undo", {organization: org, import_id: state.importId}).then(function (d) {
      state.busy = false; $("import-result-text").textContent =
        "Undone — removed " + d.removed + " transaction(s)" + (d.restored ? ", restored " + d.restored + " replaced" : "") + ". " +
        "Import again any time from the top of this page." +
        (d.restored_file ? " Source file restored to import/" + d.restored_file + "." : "");
      state.importId = null;
    }).catch(function (e) { state.busy = false; btn.disabled = !canWrite; fail(e); }); });   /* Tabs: Upload (default) / Imports (org import/ folder). */
  var filesLoaded = false; function showTab(which) { ["upload", "imports"].forEach(function (name) {
      $("import-tab-" + name).hidden = name !== which; $("import-tab-btn-" + name).setAttribute("aria-selected",
        name === which ? "true" : "false"); }); if (which === "imports" && !filesLoaded) loadFiles(); }
  function fmtSize(n) { return n < 1024 ? n + " B" :
    n < 1048576 ? (n / 1024).toFixed(1) + " KB" : (n / 1048576).toFixed(1) + " MB"; }
  function loadFiles() { if (!canWrite) return; filesLoaded = true;
    $("import-files-status").textContent = "Loading…";
    apiGet("/api/import/files?organization=" + encodeURIComponent(org))
    .then(function (d) { var list = $("import-files-list");
      list.textContent = ""; $("import-files-empty").hidden = d.files.length > 0;
      $("import-files-status").textContent = d.files.length ? d.files.length + " file(s), newest first" : "";
      d.files.forEach(function (f) { var b = el("button", "import-file-row"); b.type = "button";
        b.setAttribute("role", "option"); b.disabled = !canWrite || f.too_large;
        b.append(el("span", "import-file-name", f.name),
          el("span", "import-file-meta", fmtSize(f.size) + " · " +
            String(f.modified || "").slice(0, 16).replace("T", " ") +
            (f.too_large ? " · over the 5 MB limit" : ""))); b.addEventListener("click", function () {
          state.sourceFile = f.name; state.filename = f.name;
          state.content = ""; state.fileContent = ""; $("import-paste").value = "";
          $("import-file-name").textContent = f.name;
          preview(false); }); list.appendChild(b); }); }) .catch(function (e) { filesLoaded = false;
      $("import-files-status").textContent = ""; fail(e); }); }
  $("import-tab-btn-upload").addEventListener("click", function () { showTab("upload"); }); $("import-tab-btn-imports").addEventListener("click", function () { showTab("imports"); });
  $("import-files-refresh").addEventListener("click", loadFiles); })();
