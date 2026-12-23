/* Shared AI Suggestion sparkle for account inputs that
   lack one: Quick Entry account/from, Editing From/To
   rows, inline-edit From/To, bulk From. (Uncategorized
   editor, Import, Rules, bulk To already have their own.)
   Proposal only: Use fills the field, never saves. POST /api/ai/suggest {description, candidates,
   allow_new} -> {suggestion:{...}, applied:false}. */ (function () { "use strict";
  var A = window.hlApp || {}, org = A.org || ""; var toast = A.toast || function () {};
  /* selector -> field kind (candidate filter) */ var TARGETS = [
    ["#entry-account", "to"], ["#entry-from", "from"], [".flow-from", "from"], [".flow-to", "to"],
    [".ie-from", "from"], [".ie-to", "to"], ["#bulk-from-account", "from"]];
  var cache = {}; /* session cache: kind|desc -> suggestion */ function el(tag, cls, text) {
    var n = document.createElement(tag); if (cls) n.className = cls;
    if (text != null) n.textContent = text; return n; } function candidates(kind) {
    var list = document.getElementById("entry-account-list"); if (!list) return [];
    var want = kind === "from" ? /^(assets|liabilities|income):/ : /^(expenses|income):/;
    return Array.prototype.slice.call(list.options) .map(function (o) { return o.value; })
      .filter(function (a) { return want.test(a); }); } function descriptionFor(input) {
    var row = input.closest("[data-description]");
    if (row) return row.getAttribute("data-description") || "";
    var scope = input.closest("form, .inline-edit-box, tr, aside") || document;
    var desc = scope.querySelector( "#entry-desc, .ie-description, [name='description']");
    if (desc && desc.value) return desc.value.trim();
    var entry = document.getElementById("entry-desc"); return entry ? entry.value.trim() : ""; }
  function showProposal(box, input, s) { box.replaceChildren(); if (!s || !s.suggestion) {
      box.textContent = "No AI suggestion."; return;
    }
    box.append(el("b", null, "AI proposes " + s.suggestion + (s.is_new ? " (new)" : "") +
      (s.confidence != null ? " · " + Math.round(s.confidence * 100) + "%" : "") +
      (s.rationale ? " — " + s.rationale : "")));
    var use = el("button", null, "Use"); use.type = "button";
    use.addEventListener("mousedown", function (ev) { ev.preventDefault(); });
    use.addEventListener("click", function () { input.value = s.suggestion;
      input.dispatchEvent(new Event("input", {bubbles: true}));
      box.replaceChildren(); input.focus(); });
    var no = el("button", null, "Dismiss"); no.type = "button";
    no.addEventListener("click", function () { box.replaceChildren(); input.focus(); });
    box.append(use, no); } function suggest(input, kind, box) { var desc = descriptionFor(input);
    if (!desc) { toast("Add a description first — AI suggests from it", true); return; }
    var key = kind + "|" + desc; if (cache[key]) { showProposal(box, input, cache[key]); return; }
    box.textContent = "Asking AI…";
    A.api("POST", "/api/ai/suggest", {organization: org,
      description: desc, candidates: candidates(kind), allow_new: true}) .then(function (data) {
        cache[key] = data.suggestion || {}; showProposal(box, input, cache[key]); })
      .catch(function () { box.textContent = "AI suggestion unavailable."; }); }
  function attach(input, kind) { if (!input || input.dataset.aiSuggest) return;
    /* Skip fields that already carry a sparkle nearby. */
    var sib = input.nextElementSibling;
    if (sib && (sib.classList.contains("ai-suggest-btn") ||
        sib.id === "bulk-ai")) { input.dataset.aiSuggest = "1"; return; }
    input.dataset.aiSuggest = kind;
    var btn = el("button", "ai-suggest-btn", "✦"); btn.type = "button";
    btn.title = "AI Suggestion (I / Alt+I) — proposal only"; btn.setAttribute("aria-label",
      "AI Suggestion for " + (kind === "from" ? "From" : "To") + " account");
    var box = el("span", "ai-suggest-proposal"); input.after(btn); btn.after(box);
    btn.addEventListener("mousedown", function (ev) { ev.preventDefault(); });
    btn.addEventListener("click", function () { suggest(input, kind, box); });
    input.addEventListener("keydown", function (ev) { var aiKey = ev.key === "i" || ev.key === "I";
      /* Plain I only when the field is not being typed into
         as account text: require Alt+I, or I with empty/
         selected value is too magic — Alt+I always, plain
         I when focus came via keyboard shortcut mode is
         handled by row handlers. Here: Alt+I. */ if (ev.altKey && aiKey) {
        ev.preventDefault(); suggest(input, kind, box); } });
    input._aiSuggest = function () { suggest(input, kind, box); }; } function scan(root) {
    TARGETS.forEach(function (pair) { (root || document).querySelectorAll(pair[0])
        .forEach(function (input) { attach(input, pair[1]); }); }); } scan(document);
  /* Dynamically swapped content: search swaps, inline edit boxes, Editing-mode rows. */
  var observer = new MutationObserver(function (mutations) { mutations.forEach(function (m) {
      m.addedNodes.forEach(function (node) { if (node.nodeType !== 1) return;
        TARGETS.forEach(function (pair) { if (node.matches && node.matches(pair[0]))
            attach(node, pair[1]); }); if (node.querySelectorAll) scan(node); }); }); });
  observer.observe(document.body, {childList: true, subtree: true});
  document.addEventListener("aledger:content", function () { scan(document); });
  /* Plain I while an attached field is focused but empty:
     account names rarely start a fresh edit with I alone;
     Alt+I above is the unambiguous path. */ document.addEventListener("keydown", function (ev) {
    if (ev.altKey || ev.ctrlKey || ev.metaKey) return; if (ev.key !== "I") return; /* Shift+I */
    var active = document.activeElement;
    if (active && active._aiSuggest && !active.value) { ev.preventDefault(); active._aiSuggest(); }
  });
  window.hlAiSuggest = {scan: scan, targets: TARGETS}; })();
