/* ALedger search core — JS mirror of services/search.py +
   search_amount.py + search_fuzzy.py (one query language;
   parity vectors in tests_new/test_search.py run both).
   Fuzzy terms, "exact phrase", /regex/flags, -negative,
   $5.99 amount (abs) / -$5.99 (signed) / --$5.99 (exclude);
   unquoted spaces split terms, ALL must match. Dynamic
   filtering lives in search.js. Invalid regex/amount:
   compileQuery throws; callers keep last valid results. */
(function () {
  "use strict";
  var MAX_REGEX = 200, MAX_FIELD = 2000;
  var NESTED_Q = /\([^()]*[+*][^()]*\)\s*(?:[+*]|\{\d)/;
  var FORBIDDEN = /\\[1-9]|\(\?<?[=!]|\(\?P/;

  var SYMBOLS = {"$": "USD", "\u20aa": "ILS", "\u20ac": "EUR",
                 "\u00a3": "GBP"};
  var CODES = ["USD", "ILS", "EUR", "GBP", "BTC"];
  var AMOUNT_NUM = /^(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?$|^\.\d+$/;

  function isAmountStart(word) {
    var w = /^[+-]/.test(word) ? word.slice(1) : word;
    if (SYMBOLS[w[0]]) return true;
    var up = w.toUpperCase();
    return CODES.some(function (c) {
      return up.indexOf(c) === 0 && w.length > c.length &&
        /[0-9.]/.test(w[c.length]);
    });
  }

  /* -> {value:"-5.99", commodity, sign} | null if incomplete
     (bare $). Throws Error with user-safe message. Decimal
     string compare only — never float. */
  function parseAmount(word) {
    var sign = "abs", rest = word;
    if (/^[+-]/.test(rest)) { sign = "exact"; rest = rest.slice(1); }
    var commodity = null;
    if (SYMBOLS[rest[0]]) {
      commodity = SYMBOLS[rest[0]]; rest = rest.slice(1);
    } else {
      var up = rest.toUpperCase();
      for (var k = 0; k < CODES.length; k++) {
        var c = CODES[k];
        if (up.indexOf(c) === 0) {
          commodity = c; rest = rest.slice(c.length); break;
        }
        if (up.slice(-c.length) === c && rest.length > c.length) {
          commodity = c; rest = rest.slice(0, -c.length); break;
        }
      }
    }
    if (!commodity) throw new Error("invalid amount: " + word);
    if (rest === "") return null;
    if (!AMOUNT_NUM.test(rest))
      throw new Error("invalid amount: " + word +
        " (try $5.99 or -$5.99)");
    var value = rest.replace(/,/g, "");
    if (word[0] === "-") value = "-" + value;
    return { value: normDecimal(value), commodity: commodity,
             sign: sign };
  }

  function normDecimal(v) {
    var neg = v[0] === "-";
    if (neg || v[0] === "+") v = v.slice(1);
    var parts = v.split("."), whole = parts[0].replace(/^0+(?=\d)/, ""),
        frac = (parts[1] || "").replace(/0+$/, "");
    if (whole === "") whole = "0";
    var out = frac ? whole + "." + frac : whole;
    return neg && out !== "0" ? "-" + out : out;
  }

  function amountMatches(term, amounts) {
    return (amounts || []).some(function (cand) {
      var amount = Array.isArray(cand) ? cand[0] : cand;
      var commodity = Array.isArray(cand) ? cand[1] : null;
      if (commodity &&
          String(commodity).toUpperCase() !== term.commodity)
        return false;
      var v = normDecimal(String(amount).replace(/,/g, ""));
      if (term.sign === "abs")
        return v.replace("-", "") === term.value.replace("-", "");
      return v === term.value;
    });
  }

  function parseOne(text, i, negated) {
    var n = text.length, ch = text[i];
    if (ch === '"' || ch === "'") {
      var j = i + 1, buf = "";
      while (j < n && text[j] !== ch) {
        if (text[j] === "\\" && j + 1 < n &&
            (text[j + 1] === ch || text[j + 1] === "\\")) j++;
        buf += text[j]; j++;
      }
      return [buf ? { kind: "phrase", text: buf, flags: "",
                      negated: negated } : null,
              j < n ? j + 1 : n];
    }
    if (ch === "/") {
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
      return [pat ? { kind: "regex", text: pat, flags: flags,
                      negated: negated } : null, k];
    }
    var e = i;
    while (e < n && !/\s/.test(text[e])) e++;
    var word = text.slice(i, e);
    if (isAmountStart(word)) {
      try { if (parseAmount(word) === null) return [null, e]; }
      catch (err) { /* compileQuery reports it */ }
      return [{ kind: "amount", text: word, flags: "",
                negated: negated }, e];
    }
    return [{ kind: "fuzzy", text: word, flags: "",
              negated: negated }, e];
  }

  function parseQuery(raw) {
    var text = raw || "", terms = [], i = 0, n = text.length;
    while (i < n) {
      while (i < n && /\s/.test(text[i])) i++;
      if (i >= n) break;
      var word = text.slice(i).split(/\s/, 1)[0];
      if (word === "-" || word === "--") { i += word.length; continue; }
      var negated = false, parsed;
      if (text.slice(i, i + 2) === "\\-") {
        parsed = parseOne(text, i + 1, false);
        if (parsed[0]) terms.push(parsed[0]);
        i = parsed[1]; continue;
      }
      if (text.slice(i, i + 2) === "--" && i + 2 < n &&
          !/\s/.test(text[i + 2])) {
        negated = true; i += 2;
      } else if (text[i] === "-" && i + 1 < n &&
                 !/\s/.test(text[i + 1])) {
        if (!isAmountStart(word)) { negated = true; i += 1; }
      }
      parsed = parseOne(text, i, negated);
      if (parsed[0]) terms.push(parsed[0]);
      i = parsed[1];
    }
    return terms;
  }

  function compileTerm(term) {
    if (term.kind === "amount") {
      if (!term.amount) term.amount = parseAmount(term.text);
      return term;
    }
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

  function textMatches(terms, fields, amounts) {
    var raw = fields.filter(Boolean).map(function (f) {
      return String(f).slice(0, MAX_FIELD);
    });
    var lower = raw.map(function (f) { return f.toLowerCase(); });
    var order = { amount: 0, phrase: 1, regex: 2, fuzzy: 3 };
    var sorted = terms.slice().sort(function (a, b) {
      return order[a.kind] - order[b.kind];
    });
    return sorted.every(function (term) {
      compileTerm(term);
      var hit;
      if (term.kind === "amount") {
        hit = amountMatches(term.amount, amounts);
      } else if (term.kind === "regex") {
        hit = raw.some(function (f) { return term.rx.test(f); });
      } else if (term.kind === "phrase") {
        var p = term.text.toLowerCase();
        hit = lower.some(function (f) { return f.indexOf(p) >= 0; });
      } else {
        var t = term.text.toLowerCase();
        hit = lower.some(function (f) { return fuzzy(t, f); });
      }
      return hit !== !!term.negated;
    });
  }

  /* Special syntax present? Autocomplete fields keep their
     ranking for plain typing, switch to the full query
     language for -negative / "phrase" / /regex/ / $amount. */
  function isSpecialQuery(raw) {
    return /["'/]/.test(raw) || /(^|\s)-\S/.test(raw) ||
      /(^|\s)[+-]?[$\u20aa\u20ac\u00a3]/.test(raw) ||
      /(^|\s)(USD|ILS|EUR|GBP|BTC)[0-9.]/i.test(raw);
  }
  function matchesQuery(raw, fields, amounts) {
    return textMatches(compileQuery(raw), fields, amounts);
  }
  var api = { parseQuery: parseQuery, compileQuery: compileQuery,
              textMatches: textMatches, tolerance: tolerance,
              parseAmount: parseAmount,
              isSpecialQuery: isSpecialQuery,
              matchesQuery: matchesQuery };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
    return;
  }
  window.hlSearch = api;
})();
