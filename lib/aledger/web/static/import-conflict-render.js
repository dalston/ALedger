/* Import conflict card rendering — existing/new/modified
   transaction views like the Transactions pane (date |
   description + tags | destination + amount, status/comment,
   postings), diff highlighting, editable modified form.
   Used by import-conflicts.js (dialog state + keyboard). */
(function () { "use strict";
  var ACCOUNT_RE = /^[A-Za-z][A-Za-z0-9_-]*(:[A-Za-z0-9][A-Za-z0-9_-]*)*$/;
  function el(tag, cls, text) { var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text; return n; }
function fieldRow(label, value, diff, field) {
  var row = el("div", "conflict-field" + (diff ? " diff" : ""));
  row.setAttribute("data-field", field);
  row.append(el("span", "conflict-field-label", label),
             el("span", "conflict-field-value", value || "—"));
  return row; }
function txnView(render, diffs) {
  /* Like the Transactions pane: date | description + tags |
     destination account + amount, then status/comment and
     the full postings. Differing fields are highlighted. */
  var box = el("div", "conflict-txn");
  var flow = render.flow || {};
  var head = el("div", "conflict-txn-head");
  var date = el("span", "conflict-date" +
    (diffs.date ? " diff" : ""), render.date);
  var desc = el("span", "conflict-desc" +
    (diffs.description ? " diff" : ""), render.description);
  (render.tags || []).forEach(function (t) {
    desc.appendChild(el("span", "tag", t)); });
  var dest = el("span", "conflict-dest" +
    (diffs.account ? " diff" : ""),
    (flow.destination_label || render.account || "") + " " +
    (flow.amount || render.amount || ""));
  dest.title = flow.from_tip || "";
  head.append(date, desc, dest); box.appendChild(head);
  var status = render.status === "*" ? "cleared (*)" :
    render.status === "!" ? "pending (!)" : "posted";
  box.appendChild(fieldRow("Status", status, !!diffs.status,
                           "status"));
  box.appendChild(fieldRow("Bank", render.bank_account + " " +
    render.amount + " " + render.commodity,
    !!(diffs.bank_account || diffs.amount || diffs.commodity),
    "amount"));
  if (render.comment || diffs.comment || diffs.tags)
    box.appendChild(fieldRow("Comment", render.comment,
      !!(diffs.comment || diffs.tags), "comment"));
  var postings = el("div", "conflict-postings" +
    (diffs.postings ? " diff" : ""));
  (render.postings || []).forEach(function (p) {
    postings.appendChild(el("div", "conflict-posting",
      p.account + "  " + (p.display || ""))); });
  box.appendChild(postings);
  return box; }
function optionCard(conflict, choice, title, render, choose) {
  var card = el("section", "conflict-option option-" + choice);
  card.setAttribute("data-choice", String(choice));
  var btn = el("button", "conflict-option-btn",
               choice + " · " + title);
  btn.type = "button";
  btn.setAttribute("aria-pressed", "false");
  btn.addEventListener("click", function () {
    choose(conflict, choice); });
  card.append(btn, txnView(render, conflict.diffs || {}));
  return card; }
function modifiedCard(conflict, choose) {
  var card = optionCard(conflict, 3,
    "Modify values, then replace existing", conflict.modified,
    choose);
  var form = el("div", "conflict-modified-form");
  var render = conflict.modified;
  var fields = [["date", "Date", "date", render.date],
    ["description", "Description", "text", render.description],
    ["amount", "Bank amount (signed)", "text", render.amount],
    ["commodity", "Commodity", "text", render.commodity],
    ["account", "Account", "text", render.account],
    ["bank_account", "Bank account", "text", render.bank_account],
    ["comment", "Comment", "text", render.comment || ""],
    ["tags", "Tags (comma separated)", "text",
     (render.tags || []).join(", ")]];
  fields.forEach(function (spec) {
    var label = el("label", "conflict-edit");
    label.appendChild(el("span", "", spec[1]));
    var input = el("input"); input.type = spec[2];
    input.value = spec[3] || ""; input.name = spec[0];
    input.setAttribute("data-modified-field", spec[0]);
    if (spec[0] === "amount") input.inputMode = "decimal";
    if (spec[0] === "account") {
      input.setAttribute("list", "import-conflict-accounts"); }
    input.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault();
        choose(conflict, 3); }
      else if (ev.key === "Escape") { ev.preventDefault();
        ev.stopPropagation(); card.querySelector(
          ".conflict-option-btn").focus(); } });
    label.appendChild(input); form.appendChild(label); });
  var statusLabel = el("label", "conflict-edit");
  statusLabel.appendChild(el("span", "", "Status"));
  var select = el("select"); select.name = "status";
  select.setAttribute("data-modified-field", "status");
  [["", "posted"], ["*", "cleared (*)"], ["!", "pending (!)"]]
    .forEach(function (pair) {
      var opt = el("option", "", pair[1]); opt.value = pair[0];
      select.appendChild(opt); });
  select.value = render.status || "";
  statusLabel.appendChild(select); form.appendChild(statusLabel);
  var use = el("button", "conflict-use-modified",
               "Use modified values (3)");
  use.type = "button";
  use.addEventListener("click", function () {
    choose(conflict, 3); });
  form.appendChild(use);
  form.appendChild(el("p", "conflict-error"));
  card.appendChild(form);
  return card; }
function readModified(cardEl) {
  var edits = {}, error = "";
  cardEl.querySelectorAll("[data-modified-field]")
    .forEach(function (input) {
      var field = input.getAttribute("data-modified-field");
      var value = input.value.trim();
      edits[field] = field === "tags" ?
        value.split(",").map(function (t) { return t.trim(); })
          .filter(Boolean) : value; });
  if (!edits.date) error = "Modified date is required.";
  else if (!edits.description || edits.description.indexOf(";") >= 0)
    error = "Modified description is required (no ';').";
  else if (!/^[+-]?(\d+(\.\d*)?|\.\d+)$/.test(edits.amount))
    error = "Modified amount must be a signed decimal.";
  else if (!ACCOUNT_RE.test(edits.account) ||
           !ACCOUNT_RE.test(edits.bank_account) ||
           edits.account === edits.bank_account)
    error = "Modified accounts must be valid and differ.";
  else if (edits.comment.indexOf(";") >= 0)
    error = "Modified comment cannot contain ';'.";
  var box = cardEl.querySelector(".conflict-error");
  if (box) box.textContent = error;
  return error ? null : edits; }
  window.ALConflictRender = {el: el, txnView: txnView,
    optionCard: optionCard, modifiedCard: modifiedCard,
    readModified: readModified};
})();
