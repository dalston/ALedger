/* Long account names in fixed-size fields: when the account
   is longer than the field can show, shrink the font in
   steps and wrap at colons (colon = separator, break after
   it) onto a second line — never more than two lines, field
   height/width unchanged (no layout shift), ellipsis only
   if still overflowing at the smallest step, full name in
   title/hovertext. Inputs cannot wrap, so a non-interactive
   overlay span shows the wrapped name while the field is
   unfocused; focusing hides it and edits the real input
   (autocomplete untouched). Chips (.dest-only/.mini-acct)
   wrap in place with the same steps. Scope: Editing From/To,
   inline-edit From/To, Bulk Edit From/To, Quick Entry
   Account/From, Accounts card account, destination chips. */
(function () {
  "use strict";
  var INPUTS = ".flow-from,.flow-to,.ie-from,.ie-to," +
    "#bulk-account,#bulk-from-account,#entry-account," +
    "#entry-from,.assign-account-input";
  var CHIPS = ".dest-only,.mini-acct,.assign-suggestion-acct";
  var canvas = document.createElement("canvas");
  var ctx = canvas.getContext("2d");
  function textWidth(text, el) {
    var cs = getComputedStyle(el);
    ctx.font = cs.fontWeight + " " + cs.fontSize + " " +
      cs.fontFamily;
    return ctx.measureText(text).width;
  }
  function stepFor(text, el) {
    var avail = el.clientWidth - 18;
    if (!avail || avail < 30) return 0;
    var ratio = textWidth(text, el) / avail;
    if (ratio <= 1) return 0;
    if (ratio <= 1.45) return 1;
    if (ratio <= 2.1) return 2;
    return 3;
  }
  function wrapped(text) {
    return text.replace(/:/g, ":​");
  }
  function fitChip(el) {
    var text = (el.getAttribute("data-account") ||
      el.textContent || "").trim();
    if (!text || text.indexOf(":") < 0) return;
    el.classList.remove("acct-fit-1", "acct-fit-2", "acct-fit-3");
    var step = stepFor(text, el);
    if (step) el.classList.add("acct-fit-" + step);
    if (!el.title) el.title = text;
  }
  function fitInput(input) {
    var text = (input.value || "").trim();
    var parent = input.parentElement;
    if (!parent) return;
    parent.classList.add("acct-fit-host");
    var overlay = parent.querySelector(
      ":scope > .acct-fit-overlay");
    var step = text ? stepFor(text, input) : 0;
    input.title = text;
    if (!step) {
      input.classList.remove("acct-fit-hidden-text");
      if (overlay) overlay.hidden = true;
      return;
    }
    if (!overlay) {
      overlay = document.createElement("span");
      overlay.className = "acct-fit-overlay";
      overlay.setAttribute("aria-hidden", "true");
      parent.appendChild(overlay);
    }
    overlay.textContent = wrapped(text);
    overlay.className = "acct-fit-overlay acct-fit-" + step;
    overlay.hidden = document.activeElement === input;
    input.classList.toggle("acct-fit-hidden-text",
      document.activeElement !== input);
    if (!input.dataset.acctFitWired) {
      input.dataset.acctFitWired = "1";
      input.addEventListener("focus", function () {
        fitInput(input); });
      input.addEventListener("blur", function () {
        fitInput(input); });
      input.addEventListener("input", function () {
        fitInput(input); });
      input.addEventListener("change", function () {
        fitInput(input); });
    }
  }
  function scan(root) {
    (root || document).querySelectorAll(INPUTS)
      .forEach(fitInput);
    (root || document).querySelectorAll(CHIPS)
      .forEach(fitChip);
  }
  scan(document);
  document.addEventListener("aledger:content", function () {
    scan(document); });
  var observer = new MutationObserver(function (mutations) {
    mutations.forEach(function (m) {
      m.addedNodes.forEach(function (node) {
        if (node.nodeType === 1 && node.querySelectorAll)
          scan(node);
      });
    });
  });
  observer.observe(document.body, {childList: true,
    subtree: true});
  window.addEventListener("resize", function () {
    scan(document); });
  window.hlAccountFit = {scan: scan, stepFor: stepFor};
})();
