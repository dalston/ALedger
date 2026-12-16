/* Import page — upload/paste, mapping, preview with editable
   fuzzy categories, per-row AI suggestion (never auto-applied),
   explicit confirm, undo. Server data via textContent only. */
(function () {
  "use strict";
  var root = document.getElementById("import-page");
  if (!root) return;
  var canWrite = root.getAttribute("data-can-write") === "1";
  var org = root.getAttribute("data-organization") ||
    (window.hlOrg ? window.hlOrg() : "");
  var state = {content: "", filename: "upload.csv",
    preview: null, importId: null};
  var categories = [];
  try { categories = JSON.parse(
    document.getElementById("import-categories").textContent);
  } catch (e) { categories = []; }
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n; }
  function api(path, body) {
    if (window.hlApi) return window.hlApi("POST", path, body);
    return fetch(path, {method: "POST", headers:
      {"Content-Type": "application/json"},
      body: JSON.stringify(body)}).then(function (r) {
      return r.json().then(function (d) {
        if (!r.ok) throw new Error(d.error || r.status);
        return d; }); }); }
  function fail(err) { $("import-error").textContent =
    err && err.message ? err.message : String(err); }
  /* Fuzzy category autocomplete; a new category is allowed. */
  function fuzzyScore(query, value) {
    var q = query.toLowerCase(), v = value.toLowerCase(), qi = 0;
    if (!q) return 1;
    if (v.indexOf(q) >= 0) return 100 - v.indexOf(q);
    for (var i = 0; i < v.length && qi < q.length; i++)
      if (v[i] === q[qi]) qi++;
    return qi === q.length ? 10 : -1; }
  function attachAutocomplete(input, row) {
    var menu = null, active = -1, items = [];
    function close() { if (menu) { menu.remove(); menu = null; } }
    function choose(value) {
      input.value = value; row.category = value;
      close(); updateCounts(); }
    function paint() {
      if (menu) Array.prototype.forEach.call(menu.children,
        function (n, i) {
          n.classList.toggle("active", i === active); }); }
    function open() {
      close();
      items = categories.map(function (c) {
        return {c: c, s: fuzzyScore(input.value.trim(), c)};
      }).filter(function (x) { return x.s >= 0; })
        .sort(function (a, b) { return b.s - a.s; })
        .slice(0, 8).map(function (x) { return x.c; });
      menu = el("div", "import-cat-menu");
      menu.setAttribute("role", "listbox");
      items.forEach(function (c, i) {
        var opt = el("div", "import-cat-option", c);
        opt.setAttribute("role", "option");
        opt.addEventListener("mousedown", function (ev) {
          ev.preventDefault(); choose(c); });
        opt.addEventListener("mouseenter", function () {
          active = i; paint(); });
        menu.appendChild(opt); });
      var typed = input.value.trim();
      if (typed && categories.indexOf(typed) < 0)
        menu.appendChild(el("div", "import-cat-new",
          "New category — created on import: " + typed));
      if (menu.childNodes.length) input.parentNode.appendChild(menu);
      active = items.length ? 0 : -1; paint(); }
    input.addEventListener("focus", open);
    input.addEventListener("input", function () {
      row.category = input.value.trim(); open(); updateCounts(); });
    input.addEventListener("blur", function () {
      setTimeout(close, 120); });
    input.addEventListener("keydown", function (ev) {
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        ev.preventDefault();
        active = Math.max(0, Math.min(items.length - 1,
          active + (ev.key === "ArrowDown" ? 1 : -1)));
        paint();
      } else if (ev.key === "Enter" && items[active]) {
        ev.preventDefault(); choose(items[active]);
      } else if (ev.key === "Escape") close(); }); }
  function updateCounts() {
    if (!state.preview) return;
    var rows = state.preview.rows;
    var dup = rows.filter(function (r) {
      return r.duplicate; }).length;
    var low = rows.filter(function (r) {
      return r.low_confidence && !r.duplicate && r.include;
    }).length;
    var toImport = rows.filter(function (r) {
      return !r.duplicate && r.include; }).length;
    $("import-counts").textContent = toImport + " to import · " +
      dup + " duplicate(s) skipped · " + low + " need attention";
    $("import-confirm-btn").disabled = !canWrite || !toImport; }
  /* AI suggestion: displayed with Apply/Dismiss, never applied
     on its own. Any failure degrades to manual picking. */
  function aiCell(row) {
    var td = el("td"); td.setAttribute("data-label", "AI");
    var btn = el("button", "import-ai-btn", "AI Suggestion");
    btn.type = "button"; btn.disabled = !canWrite || row.duplicate;
    btn.addEventListener("click", function () {
      btn.disabled = true; btn.textContent = "Asking…";
      api("/api/ai/suggest", {organization: org, allow_new: true,
        description: row.description, candidates: categories})
      .then(function (d) {
        btn.disabled = false; btn.textContent = "AI Suggestion";
        var first = d.suggestions && d.suggestions[0];
        var found = d.suggestion || first || d;
        var suggestion = typeof found === "string" ? found :
          (found.suggestion || found.category || found.account);
        var confidence = d.confidence ||
          (found && found.confidence);
        if (!suggestion) { fail("AI had no suggestion."); return; }
        var box = el("span", "import-suggestion",
          "AI suggests: " + suggestion + (confidence ?
            " (" + Math.round(confidence * 100) + "%)" : ""));
        var apply = el("button", "", "Apply"); apply.type = "button";
        apply.addEventListener("click", function () {
          row.category = suggestion; row.input.value = suggestion;
          box.remove(); updateCounts(); });
        var dismiss = el("button", "", "Dismiss");
        dismiss.type = "button";
        dismiss.addEventListener("click", function () {
          box.remove(); });
        box.appendChild(apply); box.appendChild(dismiss);
        td.appendChild(box);
      }).catch(function () {
        btn.disabled = false; btn.textContent = "AI Suggestion";
        fail("AI unavailable — pick a category manually."); }); });
    td.appendChild(btn);
    return td; }
  function renderRows() {
    var tbody = $("import-rows"); tbody.textContent = "";
    var attentionOnly = $("import-attention-only").checked;
    state.preview.rows.forEach(function (row) {
      if (attentionOnly && !row.low_confidence) return;
      var tr = el("tr", row.duplicate ? "duplicate" :
        (row.low_confidence ? "low-confidence" : ""));
      var inc = el("td"); inc.setAttribute("data-label", "Include");
      var box = el("input", "import-include");
      box.type = "checkbox"; box.checked = row.include;
      box.disabled = !canWrite || row.duplicate;
      box.setAttribute("aria-label", "Include " + row.description);
      box.addEventListener("change", function () {
        row.include = box.checked; updateCounts(); });
      inc.appendChild(box); tr.appendChild(inc);
      [["Date", row.date], ["Description", row.description],
       ["Amount", row.amount]].forEach(function (pair) {
        var td = el("td", pair[0] === "Amount" ? "num" : "",
          pair[1]);
        td.setAttribute("data-label", pair[0]);
        tr.appendChild(td); });
      var catTd = el("td");
      catTd.setAttribute("data-label", "Category");
      var wrap = el("div", "import-cat-wrap");
      var input = el("input", "import-cat");
      input.value = row.category;
      input.disabled = !canWrite || row.duplicate;
      input.autocomplete = "off";
      input.setAttribute("aria-label",
        "Category for " + row.description);
      row.input = input;
      wrap.appendChild(input); catTd.appendChild(wrap);
      tr.appendChild(catTd);
      attachAutocomplete(input, row);
      var src = el("td"); src.setAttribute("data-label", "Source");
      src.appendChild(el("span", "import-badge" +
        (row.duplicate ? " dup" :
         row.low_confidence ? " warn" : ""),
        row.duplicate ? "duplicate — skipped" :
          row.source + " · " +
          Math.round(row.confidence * 100) + "%" +
          (row.low_confidence ? " · check me" : "")));
      tr.appendChild(src);
      tr.appendChild(aiCell(row));
      tbody.appendChild(tr); });
    updateCounts(); }
  function renderMapping(preview) {
    $("import-mapping").hidden = false;
    $("import-mapping-note").textContent =
      preview.mapping_source === "remembered" ?
        "Remembered your mapping for this bank — tweak if needed." :
      preview.mapping_source === "explicit" ?
        "Using your mapping." :
        "Columns detected automatically — check them, " +
        "especially date and amount.";
    document.querySelectorAll("[data-map-field]").forEach(
      function (sel) {
        var field = sel.getAttribute("data-map-field");
        sel.textContent = "";
        var none = el("option", "", "(none)"); none.value = "";
        sel.appendChild(none);
        preview.headers.forEach(function (h) {
          var opt = el("option", "", h); opt.value = h;
          sel.appendChild(opt); });
        sel.value = preview.mapping[field] || ""; });
    $("import-date-format").value = preview.date_format || ""; }
  function currentMapping() {
    var mapping = {};
    document.querySelectorAll("[data-map-field]").forEach(
      function (sel) {
        mapping[sel.getAttribute("data-map-field")] =
          sel.value || null; });
    return mapping; }
  function preview(withMapping) {
    $("import-error").textContent = "";
    var pasted = $("import-paste").value;
    if (pasted.trim()) {
      state.content = pasted;
      if (state.filename === "upload.csv")
        state.filename = "pasted.csv"; }
    if (!state.content.trim()) {
      fail("Add a CSV file or paste CSV text first."); return; }
    var body = {organization: org, filename: state.filename,
      content: state.content};
    if (withMapping) {
      body.mapping = currentMapping();
      var fmt = $("import-date-format").value.trim();
      if (fmt) body.date_format = fmt; }
    api("/api/import/preview", body).then(function (d) {
      state.preview = d;
      if (d.categories && d.categories.length)
        categories = d.categories;
      $("import-empty").hidden = true;
      $("import-result").hidden = true;
      $("import-preview").hidden = false;
      renderMapping(d); renderRows();
    }).catch(fail); }
  function confirmImport() {
    $("import-error").textContent = "";
    api("/api/import/confirm", {organization: org,
      filename: state.filename, content: state.content,
      mapping: currentMapping(),
      date_format: $("import-date-format").value.trim() || null,
      rows: state.preview.rows.map(function (r) {
        return {index: r.index, category: r.category,
          include: r.include}; }),
      learn_rules: $("import-learn").checked})
    .then(function (d) {
      state.importId = d.import_id;
      $("import-preview").hidden = true;
      $("import-result").hidden = false;
      $("import-result-text").textContent =
        "Imported " + d.imported + " transaction(s); " +
        d.skipped_duplicates + " duplicate(s) skipped" +
        (d.excluded ? ", " + d.excluded + " excluded" : "") +
        (d.learned_rules ? "; learned " + d.learned_rules +
          " rule(s) as you asked" : "") +
        ". Mapping remembered for next time.";
      $("import-undo-btn").disabled = !canWrite ||
        !d.undo_available;
    }).catch(fail); }
  function readFile(file) {
    if (!file) return;
    state.filename = file.name || "upload.csv";
    $("import-file-name").textContent = state.filename;
    file.text().then(function (text) {
      state.content = text; $("import-paste").value = "";
      preview(false);
    }).catch(fail); }
  $("import-file").addEventListener("change", function (ev) {
    readFile(ev.target.files[0]); });
  var drop = $("import-drop");
  ["dragover", "dragenter"].forEach(function (name) {
    drop.addEventListener(name, function (ev) {
      ev.preventDefault(); drop.classList.add("dragging"); }); });
  ["dragleave", "drop"].forEach(function (name) {
    drop.addEventListener(name, function (ev) {
      ev.preventDefault(); drop.classList.remove("dragging"); }); });
  drop.addEventListener("drop", function (ev) {
    if (canWrite) readFile(ev.dataTransfer.files[0]); });
  $("import-preview-btn").addEventListener("click",
    function () { preview(false); });
  $("import-remap-btn").addEventListener("click",
    function () { preview(true); });
  $("import-attention-only").addEventListener("change", renderRows);
  $("import-confirm-btn").addEventListener("click", confirmImport);
  $("import-start-over").addEventListener("click", function () {
    state.preview = null; state.content = "";
    $("import-paste").value = ""; $("import-file").value = "";
    $("import-preview").hidden = true;
    $("import-mapping").hidden = true;
    $("import-empty").hidden = false; });
  $("import-undo-btn").addEventListener("click", function () {
    if (!state.importId) return;
    api("/api/import/undo", {organization: org,
      import_id: state.importId}).then(function (d) {
      $("import-result-text").textContent =
        "Undone — removed " + d.removed + " transaction(s).";
      $("import-undo-btn").disabled = true;
      state.importId = null;
    }).catch(fail); });
})();
