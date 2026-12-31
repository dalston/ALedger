/* Organization picker: switch + owner CRUD (add / rename /
   delete-to-trash) via /api/organizations. CRUD controls are
   disabled in Read-Only mode, like other destructive actions;
   non-owners never see them (server-rendered). DOM text via
   textContent only. */
(function () {
  "use strict";
  var SLUG = /^[a-z0-9][a-z0-9_-]{0,63}$/;
  function slugify(name) {
    return name.toLowerCase().replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "").slice(0, 64)
      .replace(/-+$/, ""); }
  function validId(id) { return SLUG.test(id); }
  /* Exported for Node predicate tests. */
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {slugify: slugify, validId: validId}; }
  if (typeof document === "undefined") return;
  function $(id) { return document.getElementById(id); }
  var picker = $("org-picker"), btn = $("org-switcher"),
      menu = $("org-menu");
  if (!picker || !btn || !menu) return;
  var current = document.body.getAttribute("data-organization") || "";
  var toast = window.hlToast || function () {};

  function flash(msg) {
    try { sessionStorage.setItem("aledger-flash", msg); } catch (e) {} }
  try {
    var pending = sessionStorage.getItem("aledger-flash");
    if (pending) { sessionStorage.removeItem("aledger-flash");
      toast(pending); }
  } catch (e) {}

  function go(orgId) {
    var ev = new CustomEvent("aledger:org-switch",
      {cancelable: true, detail: {organization: orgId}});
    if (!document.dispatchEvent(ev)) return false;
    var q = new URLSearchParams(location.search);
    q.set("organization", orgId);
    location.href = location.pathname + "?" + q.toString();
    return true; }
  function reload() { location.reload(); }
  function api(method, path, body) {
    return fetch(path, {method: method,
      headers: {"Content-Type": "application/json"},
      body: body === undefined ? undefined : JSON.stringify(body)})
      .then(function (r) {
        return r.json().catch(function () { return {}; })
          .then(function (data) {
            if (!r.ok) throw new Error((data.message || data.error) ||
              ("request failed: " + r.status));
            return data; }); }); }

  /* Read-Only gate: CRUD enabled only in Editing mode. */
  function crudButtons() {
    return menu.querySelectorAll(
      ".org-rename-btn, .org-delete-btn, .org-add-btn"); }
  function syncEditGate() {
    var editing = document.body.classList.contains("editing");
    crudButtons().forEach(function (b) { b.disabled = !editing; });
    var hint = $("org-menu-hint");
    if (hint) hint.hidden = editing || !crudButtons().length; }
  new MutationObserver(syncEditGate).observe(document.body,
    {attributes: true, attributeFilter: ["class"]});
  syncEditGate();

  /* Menu open/close + keyboard. */
  function menuItems() {
    return Array.prototype.slice.call(menu.querySelectorAll(
      "button:not([disabled])")); }
  function openMenu(focusFirst) {
    menu.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    if (focusFirst) {
      var items = menuItems();
      var cur = menu.querySelector(
        '.org-row.current .org-row-main') || items[0];
      if (cur) cur.focus(); } }
  function closeMenu(refocus) {
    menu.hidden = true;
    btn.setAttribute("aria-expanded", "false");
    if (refocus) btn.focus(); }
  btn.addEventListener("click", function () {
    menu.hidden ? openMenu(false) : closeMenu(false); });
  btn.addEventListener("keydown", function (ev) {
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault(); openMenu(true); } });
  document.addEventListener("click", function (ev) {
    if (!menu.hidden && !picker.contains(ev.target))
      closeMenu(false); });
  menu.addEventListener("keydown", function (ev) {
    var items = menuItems(), i = items.indexOf(document.activeElement);
    if (ev.key === "Escape") {
      ev.preventDefault(); closeMenu(true); }
    else if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      var next = items[(i + (ev.key === "ArrowDown" ? 1 : -1)
        + items.length) % items.length];
      if (next) next.focus(); }
    else if (ev.key === "Home") {
      ev.preventDefault(); if (items[0]) items[0].focus(); }
    else if (ev.key === "End") {
      ev.preventDefault();
      if (items.length) items[items.length - 1].focus(); } });

  menu.querySelectorAll(".org-row-main").forEach(function (row) {
    row.addEventListener("click", function () {
      var orgId = row.getAttribute("data-org");
      closeMenu(false);
      if (orgId !== current) go(orgId); }); });

  /* Demo reset (picker icon + Settings -> General button). */
  function resetDemo() {
    if (!window.confirm(
        "Reset the Demo organization to the synthetic example " +
        "dataset? Prior Demo state moves to " +
        "trash/organizations/; real organizations are " +
        "untouched."))
      return;
    api("POST", "/api/demo/reset",
        {organization: "demo", confirm: true})
      .then(function () {
        flash("Demo data reset to the example dataset.");
        go("demo"); })
      .catch(function (e) { flash(e.message, true); }); }
  menu.querySelectorAll(".org-demo-reset-btn").forEach(
    function (b) {
      b.addEventListener("click", function () {
        closeMenu(false); resetDemo(); }); });
  var demoBtn = document.getElementById("demo-reset-btn");
  if (demoBtn) demoBtn.addEventListener("click", resetDemo);

  /* Dialogs. */
  function wireDialog(dialog, onSubmit) {
    dialog.querySelectorAll(".org-cancel").forEach(function (b) {
      b.addEventListener("click", function () { dialog.close(); }); });
    dialog.querySelector("form").addEventListener("submit",
      function (ev) { ev.preventDefault(); onSubmit(); }); }
  function showError(id, msg) {
    var el = $(id); el.textContent = msg || ""; el.hidden = !msg; }
  function openDialog(dialog, focusEl) {
    closeMenu(false);
    if (dialog.showModal) dialog.showModal();
    else dialog.setAttribute("open", "");
    if (focusEl) focusEl.focus(); }

  /* Add. */
  var addDialog = $("org-add-dialog"), addBtn = $("org-add-btn");
  if (addBtn && addDialog) {
    var addName = $("org-add-name"), addId = $("org-add-id"),
        idTouched = false;
    addBtn.addEventListener("click", function () {
      addName.value = ""; addId.value = ""; idTouched = false;
      showError("org-add-error", "");
      openDialog(addDialog, addName); });
    addName.addEventListener("input", function () {
      if (!idTouched) addId.value = slugify(addName.value); });
    addId.addEventListener("input", function () {
      idTouched = true; });
    wireDialog(addDialog, function () {
      var name = addName.value.trim(), id = addId.value.trim();
      if (!name) return showError("org-add-error",
        "Name is required.");
      if (!validId(id)) return showError("org-add-error",
        "Organization ID: lowercase letters, digits, '-' and " +
        "'_' only, starting with a letter or digit.");
      api("POST", "/api/organizations", {id: id, name: name})
        .then(function () {
          addDialog.close();
          flash("Organization '" + name + "' added.");
          go(id); })
        .catch(function (e) {
          showError("org-add-error", e.message); }); }); }

  /* Rename (pencil): name and/or id (directory rename). */
  var renDialog = $("org-rename-dialog"), renTarget = null;
  if (renDialog) {
    var renName = $("org-rename-name"), renId = $("org-rename-id");
    menu.querySelectorAll(".org-rename-btn").forEach(function (b) {
      b.addEventListener("click", function () {
        renTarget = b.getAttribute("data-org");
        renName.value = b.getAttribute("data-name") || renTarget;
        renId.value = renTarget;
        showError("org-rename-error", "");
        openDialog(renDialog, renName); }); });
    wireDialog(renDialog, function () {
      var name = renName.value.trim(), id = renId.value.trim();
      if (!name) return showError("org-rename-error",
        "Name is required.");
      if (!validId(id)) return showError("org-rename-error",
        "Organization ID: lowercase letters, digits, '-' and " +
        "'_' only, starting with a letter or digit.");
      api("PATCH", "/api/organizations/" +
          encodeURIComponent(renTarget),
          {name: name, new_id: id})
        .then(function () {
          renDialog.close();
          flash("Organization renamed to '" + name + "'" +
            (id !== renTarget ? " (" + id + ")" : "") + ".");
          if (renTarget === current && id !== current) go(id);
          else reload(); })
        .catch(function (e) {
          showError("org-rename-error", e.message); }); }); }

  /* Delete (trash): confirm, move to trash, switch away. */
  var delDialog = $("org-delete-dialog"), delTarget = null;
  if (delDialog) {
    var delText = $("org-delete-text"),
        delConfirm = $("org-delete-confirm"),
        delCancel = $("org-delete-cancel");
    menu.querySelectorAll(".org-delete-btn").forEach(function (b) {
      b.addEventListener("click", function () {
        delTarget = b.getAttribute("data-org");
        var name = b.getAttribute("data-name") || delTarget;
        var rows = menu.querySelectorAll(".org-row").length;
        showError("org-delete-error", "");
        if (rows <= 1) {
          delText.textContent = "'" + name + "' is the only " +
            "organization. Add another organization before " +
            "deleting this one.";
          delConfirm.hidden = true;
        } else {
          delText.textContent = "Delete organization '" + name +
            "' (" + delTarget + ")? Its directory moves to " +
            "trash/organizations/ in the data folder — nothing " +
            "is erased, and it can be recovered by moving the " +
            "directory back." +
            (delTarget === current
              ? " You are viewing it now; you will switch to " +
                "another organization." : "");
          delConfirm.hidden = false; }
        openDialog(delDialog, delCancel); }); });
    wireDialog(delDialog, function () {
      var name = delTarget;
      api("DELETE", "/api/organizations/" +
          encodeURIComponent(delTarget))
        .then(function (data) {
          delDialog.close();
          flash("Organization '" + (data.name || name) +
            "' moved to trash.");
          if (delTarget === current && data.switch_to)
            go(data.switch_to);
          else reload(); })
        .catch(function (e) {
          showError("org-delete-error", e.message); }); }); }
})();
