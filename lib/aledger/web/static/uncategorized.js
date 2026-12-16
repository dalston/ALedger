/* ALedger Uncategorized-only toggle + inline categorization.
   Toggle: Transactions button right of Read-Only (aria-pressed,
   count badge) + "u" when not typing; ?uncategorized=1 composes
   with period/accounts/search server-side. Alt+A clears it too
   (capture-phase; accounts.js owns Alt+A, unaware of this param).
   Inline: uncategorized category is button-text at rest; edit
   mode click/Enter -> input (fuzzy autocomplete, new category
   allowed, Esc/blur reverts, Enter commits via POST
   /api/transactions/categorize: backup+atomic+re-parse). AI
   Suggestion only proposes (Use fills, never commits); learned
   rule only when its checkbox is ticked. Toggle on + save: row
   leaves, counts drop, next row's category focused (queue flow).
   Journal text only via textContent. */
(function () {
  "use strict";
  var A = window.hlApp || {}, api = A.api;
  var org = A.org || document.body.dataset.organization || "";
  var toast = A.toast || function () {};
  function $(id) { return document.getElementById(id); }
  function isTyping(el) {
    if (!el) return false;
    var tag = (el.tagName || "").toLowerCase();
    return tag === "input" || tag === "textarea" || tag === "select" || el.isContentEditable;
  }
  function overlayOpen() {
    var help = $("help-overlay"), entry = $("entry-panel");
    return (help && help.classList.contains("open")) || (entry && entry.classList.contains("open"));
  }
  /* Restore edit mode after a queue reload (page exhausted). */
  try {
    if (sessionStorage.getItem("aledger-edit-restore") === "1") {
      sessionStorage.removeItem("aledger-edit-restore");
      var eb0 = $("edit-mode-btn");
      if (eb0 && A.editMode && !A.editMode()) eb0.click();
    }
  } catch (e) { /* storage unavailable: plain reload */ }
  /* ---- Toggle button + "u" shortcut ---- */
  var toggle = $("uncategorized-toggle");
  function toggleUncategorized() {
    var q = new URLSearchParams(location.search);
    if (q.get("uncategorized") === "1") q.delete("uncategorized");
    else q.set("uncategorized", "1");
    q.delete("page"); /* reset pagination on toggle */
    location.href = location.pathname + "?" + q.toString();
  }
  if (toggle) toggle.addEventListener("click", toggleUncategorized);
  document.addEventListener("keydown", function (ev) {
    if (ev.defaultPrevented || ev.ctrlKey || ev.metaKey ||
        ev.altKey || isTyping(ev.target) || overlayOpen()) return;
    if (ev.key === "u" && toggle && document.body.dataset.view === "transactions") {
      ev.preventDefault(); toggleUncategorized();
    }
  });
  /* Alt+A: also clear uncategorized (accounts.js clears the
     rest; intercept only when our param is present). */
  document.addEventListener("keydown", function (ev) {
    if (!ev.altKey || ev.ctrlKey || ev.metaKey || ev.code !== "KeyA" ||
        isTyping(ev.target) || overlayOpen()) return;
    var q = new URLSearchParams(location.search);
    if (!q.has("uncategorized")) return; /* accounts.js handles */
    ev.preventDefault(); ev.stopPropagation();
    ["account", "search", "sort", "page", "uncategorized"].forEach(function (k) { q.delete(k); });
    location.href = location.pathname + "?" + q.toString();
  }, true);
  /* Empty-state "+ Entry" opens Quick Entry like the bar button. */
  document.querySelectorAll("[data-open-entry]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var open = $("entry-open"); if (open) open.click();
    });
  });
  /* ---- Inline manual categorization ---- */
  var VALID = /^[A-Za-z0-9][A-Za-z0-9 _-]*(:[A-Za-z0-9][A-Za-z0-9 _-]*)*$/;
  function isUncat(acct) {
    var n = (acct || "").trim().toLowerCase();
    return n === "uncategorized" || n.endsWith(":uncategorized"); }
  function categories() {
    var list = $("entry-cat-list"), out = [];
    if (!list) return out;
    Array.prototype.forEach.call(list.options, function (o) {
      if (o.value && o.value.indexOf("assets:bank:") !== 0 && !isUncat(o.value)) out.push(o.value);
    });
    return out;
  }
  function fuzzy(query, items) {
    var q = query.trim().toLowerCase();
    if (!q) return items.slice(0, 12);
    function score(item) {
      var s = item.toLowerCase(), at = s.indexOf(q);
      if (at === 0) return 0;
      if (at > 0) return 1 + at / 100;
      var i = 0; /* subsequence match */
      for (var c = 0; c < s.length; c++) if (s[c] === q[i]) i++;
      return i === q.length ? 3 : -1;
    }
    return items.map(function (x) { return [score(x), x]; })
      .filter(function (p) { return p[0] >= 0; })
      .sort(function (a, b) { return a[0] - b[0] || a[1].localeCompare(b[1]); })
      .slice(0, 12).map(function (p) { return p[1]; });
  }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n; }
  var editing = null;
  function openEditor(btn) { /* one at a time */
    if (editing) return;
    if (!A.canWrite) { toast("Read-only: viewer role", true); return; }
    if (A.editMode && !A.editMode()) {
      toast("Turn on Edit mode to categorize", true);
      var eb = $("edit-mode-btn"); if (eb) eb.focus();
      return;
    }
    var row = btn.closest("tr"), index = btn.getAttribute("data-index");
    var current = btn.getAttribute("data-account") || "";
    var desc = row ? row.getAttribute("data-description") || "" : "";
    var cats = categories();
    var wrap = el("span", "uncat-editor");
    var acWrap = el("span", "rules-ac-wrap"), input = el("input", "rules-edit uncat-input");
    input.type = "text"; input.value = current;
    input.setAttribute("aria-label", "Category"); input.setAttribute("autocomplete", "off");
    var drop = el("span", "rules-ac"); drop.hidden = true;
    acWrap.append(input, drop);
    var ai = el("button", "rules-ai-btn", "AI Suggestion"); ai.type = "button";
    ai.title = "Ask AI for a category (proposal only)";
    var learnLabel = el("label", "uncat-learn");
    var learn = el("input"); learn.type = "checkbox";
    learnLabel.append(learn, document.createTextNode(" Learn rule for this description"));
    var proposal = el("span", "rules-proposal"), hint = el("span", "uncat-hint", "Enter saves · Esc reverts");
    wrap.append(acWrap, ai, learnLabel, proposal, hint);
    btn.replaceWith(wrap); editing = wrap;
    var items = [], active = -1, done = false;
    function closeDrop() { drop.hidden = true; active = -1; }
    function openDrop() {
      items = fuzzy(input.value, cats);
      drop.replaceChildren();
      items.forEach(function (item, i) {
        var b = el("button", "rules-ac-item", item); b.type = "button";
        if (i === active) b.classList.add("active");
        b.addEventListener("mousedown", function (ev) {
          ev.preventDefault(); input.value = item; closeDrop(); input.focus();
        });
        drop.append(b);
      });
      var typed = input.value.trim();
      if (typed && cats.indexOf(typed) < 0 && VALID.test(typed) && !isUncat(typed)) {
        var nb = el("button", "rules-ac-item", typed); nb.type = "button";
        nb.append(el("span", "rules-ac-new", "new category"));
        nb.addEventListener("mousedown", function (ev) {
          ev.preventDefault(); input.value = typed; closeDrop(); input.focus();
        });
        drop.append(nb);
      }
      drop.hidden = !drop.children.length;
    }
    function restore(focusBtn) {
      if (done) return;
      done = true; editing = null; wrap.replaceWith(btn);
      if (focusBtn) btn.focus();
    }
    function decrementCounts() {
      var badge = $("uncategorized-count");
      if (badge) {
        var n = Math.max(0, parseInt(badge.dataset.count || "0", 10) - 1);
        badge.dataset.count = String(n); badge.textContent = String(n);
      }
      var info = $("page-info");
      if (info) {
        var total = Math.max(0, parseInt(info.dataset.total || "0", 10) - 1);
        info.dataset.total = String(total);
        info.textContent = "Page " + info.dataset.page + " of " + info.dataset.pages +
          " · " + total + " uncategorized transactions";
        return total;
      }
      return null;
    }
    function queueNext() { /* row leaves; focus next (prev if
       last), reload for next page, or clear-queue empty state */
      var nextRow = row.nextElementSibling, prevRow = row.previousElementSibling;
      var total = decrementCounts(); row.remove();
      var target = (nextRow || prevRow) && (nextRow || prevRow).querySelector(".uncat-cat-btn");
      if (target) {
        (nextRow || prevRow).classList.add("cursor");
        target.focus(); target.scrollIntoView({block: "nearest"}); return;
      }
      if (total > 0) { /* more on another page */
        try { sessionStorage.setItem("aledger-edit-restore", "1"); }
        catch (e) { /* plain reload */ }
        location.reload(); return;
      }
      var tableWrap = document.querySelector(".table-wrap");
      if (tableWrap) {
        var empty = el("div", "empty txn-empty");
        var p = el("p", null, "No uncategorized transactions match the current period/filters. Queue clear here.");
        var actions = el("p"), q = new URLSearchParams(location.search);
        q.delete("uncategorized"); q.delete("page");
        var off = el("a", "import-btn", "Turn off Uncategorized only");
        off.href = location.pathname + "?" + q.toString();
        var imp = el("a", "import-btn", "⇪ Import CSV");
        var iq = new URLSearchParams(location.search);
        imp.href = "/import?" + iq.toString();
        actions.append(off, document.createTextNode(" "), imp); empty.append(p, actions);
        tableWrap.replaceWith(empty);
      }
      if (toggle) toggle.focus();
    }
    function commit() {
      var value = input.value.trim();
      if (!VALID.test(value) || isUncat(value)) {
        input.classList.add("invalid");
        toast("Pick a valid category (not uncategorized)", true);
        input.focus(); return;
      }
      if (value === current) { restore(true); return; }
      done = true; editing = null; input.disabled = true; ai.disabled = true;
      wrap.setAttribute("aria-busy", "true");
      api("POST", "/api/transactions/categorize", {
        organization: org, index: Number(index), account: value,
        learn_rule: learn.checked, expected_account: current
      }).then(function (data) {
        var msg = "Categorized as " + value + ".";
        if (learn.checked) msg += data.rule_saved ? " Rule learned." :
          " No rule saved (one already matches).";
        toast(msg);
        var q = new URLSearchParams(location.search);
        if (q.get("uncategorized") === "1" && row) {
          wrap.replaceWith(btn); /* row removed by queueNext */
          queueNext();
        } else {
          btn.textContent = value; btn.setAttribute("data-account", value);
          btn.setAttribute("aria-label", "Categorize " + value);
          if (row) row.setAttribute("data-category", value);
          wrap.replaceWith(btn); btn.focus(); decrementCounts();
        }
      }).catch(function (e) {
        done = false; editing = wrap; input.disabled = false; ai.disabled = false;
        wrap.removeAttribute("aria-busy");
        toast(e.message, true); input.focus(); input.select();
      });
    }
    ai.addEventListener("mousedown", function (ev) { ev.preventDefault(); });
    ai.addEventListener("click", function () {
      proposal.textContent = "Asking AI…";
      api("POST", "/api/ai/suggest", {
        organization: org, descriptions: [desc],
        candidates: cats, allow_new: true
      }).then(function (data) {
        var first = data.suggestions && data.suggestions[0];
        var obj = (data.suggestion && typeof data.suggestion === "object") ? data.suggestion : first;
        var s = (typeof data.suggestion === "string" && data.suggestion) ||
          (obj && (obj.suggestion || obj.category || obj.account));
        proposal.replaceChildren();
        if (!s || typeof s !== "string") { proposal.textContent = "No AI suggestion."; return; }
        var label = "AI proposes " + s + (obj && obj.is_new ? " (new)" : "") +
          (obj && obj.confidence != null ? " · " + Math.round(obj.confidence * 100) + "%" : "");
        proposal.append(el("b", null, label));
        var use = el("button", null, "Use"); use.type = "button";
        use.addEventListener("mousedown", function (ev) { ev.preventDefault(); });
        use.addEventListener("click", function () {
          input.value = s; proposal.replaceChildren(); input.focus(); input.select();
        });
        var no = el("button", null, "Dismiss"); no.type = "button";
        no.addEventListener("click", function () {
          proposal.replaceChildren(); input.focus();
        });
        proposal.append(use, no);
      }).catch(function () { proposal.textContent = "AI suggestion unavailable."; });
    });
    input.addEventListener("input", function () {
      input.classList.remove("invalid"); active = -1; openDrop();
    });
    input.addEventListener("focus", openDrop);
    input.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") {
        ev.preventDefault();
        if (!drop.hidden && active >= 0 && items[active]) {
          input.value = items[active]; closeDrop(); return;
        }
        commit();
      } else if (ev.key === "Escape") {
        ev.preventDefault(); ev.stopPropagation(); restore(true);
      } else if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        ev.preventDefault();
        if (drop.hidden) { openDrop(); return; }
        active = Math.max(-1, Math.min(items.length - 1,
          active + (ev.key === "ArrowDown" ? 1 : -1)));
        openDrop();
      }
    });
    wrap.addEventListener("focusout", function () {
      setTimeout(function () {
        if (!done && editing === wrap && !wrap.contains(document.activeElement)) restore(false);
      }, 150);
    });
    input.focus(); input.select(); openDrop();
  }
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest && ev.target.closest(".uncat-cat-btn");
    if (btn) openEditor(btn); });
})();
