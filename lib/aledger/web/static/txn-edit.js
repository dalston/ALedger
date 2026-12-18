/* Inline transaction editing (no dialog): Edit icon / E
   turns the row itself into fields — date, description,
   From account, To account, amount, status, tags, comment.
   Enter/✓ commits via PATCH /api/entry/<n> (shared
   entry.logic: backup + re-parse), Esc/✕ reverts to the
   exact prior row. Editing-mode From/To fields in the
   Account column commit on Enter/blur, Esc reverts. */
(function () {
  "use strict";
  var A = window.hlApp;
  function field(label, value, cls, list) {
    var wrap = document.createElement("label");
    wrap.className = "inline-field";
    var span = document.createElement("span");
    span.textContent = label;
    var input = document.createElement("input");
    input.className = cls; input.value = value || "";
    input.autocomplete = "off";
    input.setAttribute("aria-label", label);
    if (list) input.setAttribute("list", list);
    wrap.append(span, input);
    return wrap;
  }
  function val(row, cls) {
    var el = row.querySelector("." + cls);
    return el ? el.value.trim() : "";
  }
  function validate(v) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(v.date))
      return "Date must be YYYY-MM-DD";
    if (!v.description) return "Description is required";
    if (v.simple) {
      if (!v.from_account || !v.account)
        return "From and To accounts are required";
      if (v.from_account === v.account)
        return "From and To accounts must differ";
      if (!/^[+-]?(\d+(\.\d*)?|\.\d+)$/.test(
          v.amount.replace(/[$,]/g, "")))
        return "Amount must be a number";
    }
    if (["", "*", "!"].indexOf(v.status) < 0)
      return "Status must be blank, * or !";
    return "";
  }
  function commit(span, v, done) {
    var body = {organization: A.org, description: v.description,
      date: v.date, status: v.status,
      tags: v.tags ? v.tags.split(",").map(function (s) {
        return s.trim(); }).filter(Boolean) : [],
      comment: v.comment};
    if (v.simple) {
      body.account = v.account;
      body.from_account = v.from_account;
      body.amount = v.amount.replace(/[$,]/g, "");
    }
    A.api("PATCH", "/api/entry/" +
      span.getAttribute("data-index"), body)
      .then(function () { A.toast("Saved."); location.reload(); })
      .catch(function (e) { A.toast(e.message, true); if (done) done(); });
  }
  function start(span) {
    var row = span.closest("tr, .mini-txn");
    if (!row || row.classList.contains("inline-editing")) return;
    var original = row.innerHTML;
    var simple = span.getAttribute("data-simple") !== "0";
    row.classList.add("inline-editing");
    var box = document.createElement("div");
    box.className = "inline-edit-box";
    box.append(
      field("Date", span.getAttribute("data-date"), "ie-date"),
      field("Description", span.getAttribute("data-description"),
            "ie-description"),
      field("From", span.getAttribute("data-from"), "ie-from",
            "entry-account-list"),
      field("To", span.getAttribute("data-account"), "ie-to",
            "entry-account-list"),
      field("Amount", span.getAttribute("data-amount-value") ||
            span.getAttribute("data-amount"), "ie-amount"),
      field("Status (* !)", span.getAttribute("data-status"),
            "ie-status"),
      field("Tags (comma)", span.getAttribute("data-tags"),
            "ie-tags"),
      field("Comment", span.getAttribute("data-comment"),
            "ie-comment"));
    if (!simple) {
      box.querySelectorAll(".ie-from,.ie-to,.ie-amount")
        .forEach(function (i) { i.disabled = true; });
      var note = document.createElement("p");
      note.className = "inline-edit-note";
      note.textContent = "Split transaction: From/To/amount " +
        "are edited in Files; header fields edit here.";
      box.appendChild(note);
    }
    var err = document.createElement("p");
    err.className = "inline-edit-error"; err.setAttribute("role", "alert");
    var btns = document.createElement("div");
    btns.className = "inline-edit-btns";
    var save = document.createElement("button");
    save.type = "button"; save.className = "icon-btn";
    save.textContent = "✓";
    save.setAttribute("aria-label", "Save transaction (Enter)");
    save.setAttribute("data-tip", "Save transaction (Enter)");
    var cancel = document.createElement("button");
    cancel.type = "button"; cancel.className = "icon-btn";
    cancel.textContent = "✕";
    cancel.setAttribute("aria-label", "Cancel editing (Esc)");
    cancel.setAttribute("data-tip", "Cancel editing (Esc)");
    btns.append(save, cancel); box.append(err, btns);
    if (row.tagName === "TR") {
      var cell = document.createElement("td");
      cell.colSpan = row.cells.length; cell.appendChild(box);
      row.innerHTML = ""; row.appendChild(cell);
    } else {
      row.innerHTML = ""; row.appendChild(box);
    }
    function revert() {
      row.innerHTML = original;
      row.classList.remove("inline-editing");
      row.focus();
    }
    function go() {
      var v = {date: val(box, "ie-date"),
        description: val(box, "ie-description"),
        from_account: val(box, "ie-from"),
        account: val(box, "ie-to"),
        amount: val(box, "ie-amount"),
        status: val(box, "ie-status"), tags: val(box, "ie-tags"),
        comment: val(box, "ie-comment"), simple: simple};
      var problem = validate(v);
      if (problem) { err.textContent = problem; return; }
      save.disabled = cancel.disabled = true;
      commit(span, v, function () {
        save.disabled = cancel.disabled = false; });
    }
    save.addEventListener("click", go);
    cancel.addEventListener("click", revert);
    box.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault(); go(); }
      if (ev.key === "Escape") {
        ev.preventDefault(); ev.stopPropagation(); revert(); }
    });
    var first = box.querySelector(".ie-description");
    first.focus(); first.select();
  }
  window.hlTxnEdit = {start: start, validate: validate};

  /* Editing-mode From/To fields (Account column): Enter or
     blur commits that pair, Esc reverts the field. */
  document.addEventListener("keydown", function (ev) {
    var input = ev.target.closest &&
      ev.target.closest(".flow-from,.flow-to");
    if (!input) return;
    if (ev.key === "Escape") {
      input.value = input.defaultValue; input.blur(); }
    if (ev.key === "Enter") { ev.preventDefault(); input.blur(); }
  });
  document.addEventListener("focusout", function (ev) {
    var input = ev.target.closest &&
      ev.target.closest(".flow-from,.flow-to");
    if (!input || input.value.trim() === input.defaultValue) return;
    if (!A.editMode() || !A.canWrite) {
      input.value = input.defaultValue; return; }
    var wrap = input.closest(".flow-edit");
    var from = wrap.querySelector(".flow-from").value.trim();
    var to = wrap.querySelector(".flow-to").value.trim();
    if (!from || !to || from === to) {
      A.toast("From and To accounts must differ", true);
      input.value = input.defaultValue; return; }
    /* Amount rides along: entry.logic's account/from pair
       is counter/other, so destination amount (positive)
       must be sent or income/refund signs would flip. */
    var body = {organization: A.org, account: to,
      from_account: from};
    var amt = wrap.getAttribute("data-amount-value");
    if (amt) body.amount = amt;
    A.mutate("PATCH", "/api/entry/" +
      wrap.getAttribute("data-index"), body);
  });
  /* Touch: long-press destination chip shows From tip
     (hover/focus use data-tip tooltip in txn-actions.js). */
  var pressTimer = null;
  document.addEventListener("touchstart", function (ev) {
    var el = ev.target.closest && ev.target.closest(".dest-only");
    if (!el) return;
    pressTimer = setTimeout(function () { el.focus(); }, 450);
  }, {passive: true});
  ["touchend", "touchmove", "touchcancel"].forEach(function (name) {
    document.addEventListener(name, function () {
      clearTimeout(pressTimer); }, {passive: true});
  });
})();
