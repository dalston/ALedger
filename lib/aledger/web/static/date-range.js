/* ALedger period-bar date range — the range is shown once;
   click it, Tab to it, or Alt+D and it becomes an editable
   text field. Enter (or blur with a changed value) applies
   by submitting ?range=<text>: the server parses it with
   the shared fuzzy-date service (core.fuzzy_dates — no JS
   mirror to drift), keeps the previous range + shows an
   in-page error when the text is unreadable. Esc cancels.
   Tab with an unchanged value just moves on through the bar. */
(function () {
  "use strict";
  var btn = document.getElementById("tp-range");
  var form = document.getElementById("tp-date-form");
  var input = document.getElementById("tp-range-input");
  var error = document.getElementById("tp-range-error");
  if (!btn || !form || !input) return;
  var editing = false, submitting = false;
  var original = input.value, suppressFocus = false;

  function open() {
    if (editing) { input.focus(); input.select(); return; }
    editing = true;
    original = input.value;
    btn.hidden = true;
    form.hidden = false;
    input.focus();
    input.select();
  }
  function close(refocus) {
    editing = false;
    form.hidden = true;
    btn.hidden = false;
    if (refocus) {
      /* Returning focus must not instantly reopen the editor;
         the next genuine Tab/click still does. */
      suppressFocus = true;
      btn.focus();
    }
  }
  function cancel() {
    input.value = original;
    if (error) { error.textContent = ""; error.hidden = true; }
    input.removeAttribute("aria-invalid");
    close(true);
  }
  function changed() {
    return input.value.trim() !== original.trim();
  }
  function showError(msg) {
    if (!error) return;
    error.textContent = msg;
    error.hidden = false;
    input.setAttribute("aria-invalid", "true");
  }
  /* Live filter state (search syncs the URL as you type) wins
     over the server-rendered hidden fields; organization /
     period / previous begin+end stay as rendered. Month and
     page drop: the new range drives both. */
  function syncHidden() {
    var q = new URLSearchParams(location.search);
    ["search", "sort", "account", "uncategorized"].forEach(
      function (name) {
        form.querySelectorAll(
          'input[type="hidden"][name="' + name + '"]')
          .forEach(function (el) { el.remove(); });
        q.getAll(name).forEach(function (value) {
          var field = document.createElement("input");
          field.type = "hidden";
          field.name = name;
          field.value = value;
          form.appendChild(field);
        });
      });
  }
  function apply() {
    if (!input.value.trim()) {
      showError("Type a date range — 'last month', 'ytd', " +
        "'2026-01-01 to 2026-01-31' — or Esc to cancel.");
      input.focus();
      return;
    }
    submitting = true;
    syncHidden();
    form.submit();
  }

  btn.addEventListener("click", open);
  btn.addEventListener("focus", function () {
    if (suppressFocus) return;
    open();
  });
  btn.addEventListener("blur", function () {
    suppressFocus = false;
  });
  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    if (submitting) return;
    if (!changed() && !(error && error.textContent)) {
      close(true);  /* Enter on the current range: no-op */
      return;
    }
    if (!changed()) { input.focus(); input.select(); return; }
    apply();
  });
  input.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      cancel();
    } else if (ev.key === "Tab") {
      ev.preventDefault();
      if (changed()) { apply(); return; }
      /* Unchanged: close and continue tabbing through the bar
         (the button stands in for the field in tab order). */
      var bar = document.getElementById("time-period-bar");
      var items = Array.prototype.filter.call(
        bar.querySelectorAll("a[href],button:not([disabled])"),
        function (el) {
          return el.offsetParent !== null || el === btn;
        });
      var i = items.indexOf(btn);
      var next = items[i + (ev.shiftKey ? -1 : 1)];
      close(false);
      if (next) next.focus();
    }
  });
  /* Blur commits a changed value, cancels an unchanged one.
     Deferred + hasFocus guard: switching apps must not apply. */
  input.addEventListener("focusout", function (ev) {
    if (submitting || !editing) return;
    if (ev.relatedTarget && form.contains(ev.relatedTarget))
      return;  /* Go button: the submit handler decides */
    setTimeout(function () {
      if (submitting || !editing) return;
      if (!document.hasFocus()) return;  /* window blur */
      if (document.activeElement === input) return;
      if (changed()) apply();
      else close(false);
    }, 0);
  });
  document.addEventListener("keydown", function (ev) {
    if (!window.hlKeys || !window.hlKeys.isDateRangeKey(ev))
      return;
    var help = document.getElementById("help-overlay");
    var entry = document.getElementById("entry-panel");
    if ((help && help.classList.contains("open")) ||
        (entry && entry.classList.contains("open"))) return;
    ev.preventDefault();
    open();
  });
  /* A rejected range reopens for fixing, previous range kept
     (the button label behind it already shows that range). */
  if (error && error.textContent.trim()) open();
  window.hlDateRange = {open: open, cancel: cancel,
    isEditing: function () { return editing; }};
})();
