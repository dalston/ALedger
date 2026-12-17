/* ALedger search — JS mirror of services/search.py (one query
   language; parity vectors in tests_new/test_search.py run
   both). Fuzzy terms, "exact phrase", /regex/flags; unquoted
   spaces split terms, ALL must match. Dynamic filtering:
   typing in #search-box debounces 150ms, fetches the same view
   server-filtered, swaps #content around the live search box
   (focus/caret preserved), history.replaceState updates URL.
   Invalid regex: field marked, message shown, last valid
   results kept — never match-all, never crash. */
(function () {
  "use strict";
  var MAX_REGEX = 200, MAX_FIELD = 2000;
  var NESTED_Q = /\([^()]*[+*][^()]*\)\s*(?:[+*]|\{\d)/;
  var FORBIDDEN = /\\[1-9]|\(\?<?[=!]|\(\?P/;

  function parseQuery(raw) {
    var text = raw || "", terms = [], i = 0, n = text.length;
    while (i < n) {
      while (i < n && /\s/.test(text[i])) i++;
      if (i >= n) break;
      var ch = text[i];
      if (ch === '"' || ch === "'") {
        var j = i + 1, buf = "";
        while (j < n && text[j] !== ch) {
          if (text[j] === "\\" && j + 1 < n &&
              (text[j + 1] === ch || text[j + 1] === "\\")) j++;
          buf += text[j]; j++;
        }
        if (buf) terms.push({ kind: "phrase", text: buf, flags: "" });
        i = j < n ? j + 1 : n;
      } else if (ch === "/") {
        var k = i + 1, pat = "", inClass = false;
        while (k < n) {
          var c = text[k];
          if (c === "\\" && k + 1 < n) {
            pat += text.slice(k, k + 2); k += 2; continue;
          }
          if (c === "[") inClass = true;
          else if (c === "]") inClass = false;
          else if (c === "/" && !inClass) break;
          pat += c; k++;
        }
        var flags = "";
        if (k < n) {
          k++;
          var start = k;
          while (k < n && /[A-Za-z]/.test(text[k])) k++;
          flags = text.slice(start, k);
        }
        if (pat) terms.push({ kind: "regex", text: pat, flags: flags });
        i = k;
      } else {
        var e = i;
        while (e < n && !/\s/.test(text[e])) e++;
        terms.push({ kind: "fuzzy", text: text.slice(i, e), flags: "" });
        i = e;
      }
    }
    return terms;
  }

  function compileTerm(term) {
    if (term.kind !== "regex" || term.rx) return term;
    if (term.text.length > MAX_REGEX)
      throw new Error("regex too long (max 200 chars)");
    if (FORBIDDEN.test(term.text))
      throw new Error("regex: backreferences/lookaround not supported");
    if (NESTED_Q.test(term.text))
      throw new Error("regex: nested quantifiers not allowed");
    var bad = term.flags.split("").filter(function (f) {
      return "imsc".indexOf(f) < 0;
    });
    if (bad.length)
      throw new Error("regex: unknown flag(s) " + bad.join("") +
        " (use i, m, s, c)");
    var opts = "";
    if (term.flags.indexOf("c") < 0) opts += "i";
    if (term.flags.indexOf("m") >= 0) opts += "m";
    if (term.flags.indexOf("s") >= 0) opts += "s";
    try { term.rx = new RegExp(term.text, opts); }
    catch (err) { throw new Error("invalid regex: " + err.message); }
    return term;
  }

  function compileQuery(raw) {
    var terms = parseQuery(raw);
    terms.forEach(compileTerm);
    return terms;
  }

  function tolerance(len) { return len <= 4 ? 0 : len <= 6 ? 1 : 2; }

  function approx(term, text, tol) {
    var m = term.length, prev = [], i, j;
    for (i = 0; i <= m; i++) prev.push(i);
    for (j = 1; j <= text.length; j++) {
      var cur = [0];
      for (i = 1; i <= m; i++) {
        cur.push(Math.min(prev[i] + 1, cur[i - 1] + 1,
          prev[i - 1] + (term[i - 1] === text[j - 1] ? 0 : 1)));
      }
      if (cur[m] <= tol) return true;
      prev = cur;
    }
    return false;
  }

  function subsequence(term, text) {
    var limit = term.length + 4;
    for (var s = 0; s < text.length; s++) {
      if (text[s] !== term[0]) continue;
      if (s && /[a-z0-9]/.test(text[s - 1])) continue;
      var pos = s, ok = true;
      for (var t = 1; t < term.length; t++) {
        pos = text.indexOf(term[t], pos + 1);
        if (pos < 0 || pos - s + 1 > limit) { ok = false; break; }
      }
      if (ok) return true;
    }
    return false;
  }

  function fuzzy(term, text) {
    if (text.indexOf(term) >= 0) return true;
    var tol = tolerance(term.length);
    var uniq = term.split("").filter(function (c, i, a) {
      return a.indexOf(c) === i;
    });
    var shared = uniq.filter(function (c) {
      return text.indexOf(c) >= 0;
    }).length;
    if (tol && shared >= uniq.length - tol && approx(term, text, tol))
      return true;
    return term.length >= 3 && shared >= uniq.length &&
      subsequence(term, text);
  }

  function textMatches(terms, fields) {
    var raw = fields.filter(Boolean).map(function (f) {
      return String(f).slice(0, MAX_FIELD);
    });
    var lower = raw.map(function (f) { return f.toLowerCase(); });
    return terms.every(function (term) {
      if (term.kind === "regex") {
        compileTerm(term);
        return raw.some(function (f) { return term.rx.test(f); });
      }
      if (term.kind === "phrase") {
        var p = term.text.toLowerCase();
        return lower.some(function (f) { return f.indexOf(p) >= 0; });
      }
      var t = term.text.toLowerCase();
      return lower.some(function (f) { return fuzzy(t, f); });
    });
  }

  var api = { parseQuery: parseQuery, compileQuery: compileQuery,
              textMatches: textMatches, tolerance: tolerance };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
    return;
  }
  window.hlSearch = api;

  /* ---- dynamic filtering (browser only) ---- */
  function init() {
    var box = document.getElementById("search-box");
    var content = document.getElementById("content");
    if (!box || !content) return;
    var form = box.closest("form");
    var timer = null, seq = 0, lastValid = box.value;
    try { compileQuery(box.value); } catch (e) { lastValid = ""; }

    function showError(msg) {
      var el = document.getElementById("search-error");
      if (el) { el.textContent = msg || ""; el.hidden = !msg; }
      if (msg) box.setAttribute("aria-invalid", "true");
      else box.removeAttribute("aria-invalid");
    }

    function apply(html, url) {
      var doc = new DOMParser().parseFromString(html, "text/html");
      var fresh = doc.getElementById("content");
      if (!fresh) return;
      /* Swap everything except the live search form so focus
         and caret survive; refresh pills inside the form. */
      var freshForm = fresh.querySelector(".global-search-bar");
      Array.prototype.slice.call(content.children).forEach(
        function (node) {
          if (node !== form) node.remove();
        });
      Array.prototype.slice.call(fresh.children).forEach(
        function (node) {
          if (freshForm && node === freshForm) return;
          content.appendChild(document.importNode(node, true));
        });
      if (freshForm && form) {
        var tags = form.querySelector(".filter-tags");
        var freshTags = freshForm.querySelector(".filter-tags");
        if (tags && freshTags) tags.innerHTML = freshTags.innerHTML;
        var reset = form.querySelector(".reset-filters-btn");
        var freshReset = freshForm.querySelector(".reset-filters-btn");
        if (reset && freshReset)
          reset.setAttribute("href", freshReset.getAttribute("href"));
      }
      /* Uncategorized badge lives in the period bar. */
      var badge = document.querySelector("#uncategorized-count");
      var freshBadge = doc.querySelector("#uncategorized-count");
      if (badge && freshBadge) {
        badge.textContent = freshBadge.textContent;
        badge.setAttribute("data-count",
          freshBadge.getAttribute("data-count"));
      }
      history.replaceState(null, "", url);
      document.dispatchEvent(new CustomEvent("aledger:content"));
    }

    function run() {
      var value = box.value;
      try { compileQuery(value); }
      catch (err) { showError(err.message); return; }
      showError("");
      lastValid = value;
      var url = new URL(location.href);
      if (value) url.searchParams.set("search", value);
      else url.searchParams.delete("search");
      url.searchParams.delete("page"); /* pagination reset */
      var mine = ++seq;
      box.setAttribute("aria-busy", "true");
      fetch(url.toString(), { headers: { "X-Requested-With": "fetch" } })
        .then(function (r) { return r.text(); })
        .then(function (html) {
          if (mine !== seq) return;
          box.removeAttribute("aria-busy");
          if (box.value === value) apply(html, url.toString());
        })
        .catch(function () {
          if (mine === seq) {
            box.removeAttribute("aria-busy");
            showError("search failed — connection problem");
          }
        });
    }

    box.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(run, 150);
    });
    box.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && box.value) {
        ev.preventDefault();
        ev.stopPropagation();
        box.value = "";
        clearTimeout(timer);
        run();
      }
    });
    if (form) form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      clearTimeout(timer);
      run();
    });
  }
  if (document.readyState === "loading")
    document.addEventListener("DOMContentLoaded", init);
  else init();
})();
