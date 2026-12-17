/* Account colours — JS mirror of services/account_colors.py
   (parity-tested). Golden-angle hue walk, 64-entry index per
   theme; top-level family colour inherited by descendants;
   overrides in localStorage "aledger-account-colors"
   {account:{index,bold}} apply by index across themes.
   Colour is never the only signal: account name text stays. */
(function () {
  "use strict";
  var SIZE = 64, START = 210, GOLDEN = 137.508;
  var ANCHOR = {
    dark: [0.72, 0.84, 0.42, 0.20],
    light: [0.72, 0.24, 0.55, 0.90],
    forest: [0.62, 0.85, 0.38, 0.19]
  };
  var TOPS = ["assets", "liabilities", "equity", "income",
              "expenses"];
  function hue(i) { return (START + i * GOLDEN) % 360; }
  function nearest(target) {
    var best = 0, bd = 1e9;
    for (var i = 0; i < SIZE; i++) {
      var d = Math.abs(hue(i) - target);
      d = Math.min(d, 360 - d);
      if (d < bd) { bd = d; best = i; }
    }
    return best;
  }
  var DEFAULTS = {
    expenses: {index: nearest(50), bold: true},
    assets: {index: nearest(130), bold: true},
    liabilities: {index: 7, bold: false},
    income: {index: nearest(190), bold: true},
    equity: {index: nearest(275), bold: false}
  };
  function hslHex(h, s, l) {
    var c = (1 - Math.abs(2 * l - 1)) * s;
    var x = c * (1 - Math.abs(((h / 60) % 2) - 1));
    var m = l - c / 2, rgb;
    if (h < 60) rgb = [c, x, 0];
    else if (h < 120) rgb = [x, c, 0];
    else if (h < 180) rgb = [0, c, x];
    else if (h < 240) rgb = [0, x, c];
    else if (h < 300) rgb = [x, 0, c];
    else rgb = [c, 0, x];
    return "#" + rgb.map(function (v) {
      var n = Math.round((v + m) * 255).toString(16);
      return n.length < 2 ? "0" + n : n;
    }).join("");
  }
  function theme() {
    var r = document.documentElement;
    return r.classList.contains("light") ? "light"
      : r.classList.contains("forest") ? "forest" : "dark";
  }
  function palette(name) {
    var a = ANCHOR[name] || ANCHOR.dark, out = [];
    for (var i = 0; i < SIZE; i++) {
      var grey = i % 8 === 7;
      out.push({index: i, hue: Math.round(hue(i) * 100) / 100,
        fg: hslHex(hue(i), grey ? 0.08 : a[0], a[1]),
        bg: hslHex(hue(i), grey ? 0.06 : a[2], a[3])});
    }
    return out;
  }
  function overrides() {
    try {
      return JSON.parse(localStorage.getItem(
        "aledger-account-colors") || "{}");
    } catch (e) { return {}; }
  }
  function saveOverrides(o) {
    try {
      localStorage.setItem("aledger-account-colors",
        JSON.stringify(o));
    } catch (e) { /* private mode: session only */ }
  }
  function knownAccounts() {
    var seen = {};
    document.querySelectorAll("[data-account]").forEach(
      function (el) {
        var a = el.getAttribute("data-account");
        if (a) seen[a] = true;
      });
    return Object.keys(seen).sort();
  }
  function assign(accounts, ov) {
    var tops = {}, used = {}, out = {}, nxt = 0;
    accounts.forEach(function (a) {
      if (a) tops[a.split(":")[0].toLowerCase()] = true;
    });
    Object.keys(DEFAULTS).forEach(function (k) {
      used[DEFAULTS[k].index] = true;
    });
    Object.keys(ov).forEach(function (k) {
      if (ov[k] && ov[k].index != null) used[ov[k].index] = true;
    });
    Object.keys(tops).sort().forEach(function (top) {
      if (ov[top]) out[top] = ov[top];
      else if (DEFAULTS[top]) out[top] = DEFAULTS[top];
      else {
        while (used[nxt]) nxt++;
        out[top] = {index: nxt % SIZE, bold: false};
        used[nxt % SIZE] = true; nxt++;
      }
    });
    return out;
  }
  function resolve(account, assignments, ov) {
    if (ov[account]) return ov[account];
    var parts = account.split(":");
    for (var n = parts.length - 1; n > 0; n--) {
      var anc = parts.slice(0, n).join(":");
      if (ov[anc]) return ov[anc];
    }
    var top = (parts[0] || "").toLowerCase();
    return assignments[top] || DEFAULTS[top] ||
      {index: 0, bold: false};
  }
  function apply() {
    /* Autocomplete suggestions: tag items whose text is a
       known account so they colour like everywhere else. */
    var known = {};
    knownAccounts().forEach(function (a) { known[a] = true; });
    document.querySelectorAll(
      ".ac-item,.rules-ac-item,.autocomplete-item")
      .forEach(function (el) {
        var t = el.textContent.trim().split(/\s+/)[0];
        if (known[t] && !el.getAttribute("data-account"))
          el.setAttribute("data-account", t);
      });
    var ov = overrides(), pal = palette(theme());
    var assignments = assign(knownAccounts(), ov);
    document.querySelectorAll("[data-account]").forEach(
      function (el) {
        var a = el.getAttribute("data-account");
        if (!a) return;
        var c = resolve(a, assignments, ov);
        var entry = pal[c.index % SIZE];
        el.style.setProperty("--acct-fg", entry.fg);
        el.style.setProperty("--acct-bg", entry.bg);
        el.classList.toggle("acct-bold", !!c.bold);
        el.classList.add("acct-colored");
        el.setAttribute("data-color-index", c.index);
      });
  }
  var timer = null;
  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(apply, 60);
  }
  if (typeof document !== "undefined" &&
      document.querySelectorAll) {
    apply();
    new MutationObserver(schedule).observe(document.body,
      {childList: true, subtree: true});
    new MutationObserver(schedule).observe(
      document.documentElement,
      {attributes: true, attributeFilter: ["class"]});
  }
  window.hlAccountColors = {
    SIZE: SIZE, TOPS: TOPS, DEFAULTS: DEFAULTS,
    palette: palette, theme: theme, overrides: overrides,
    saveOverrides: saveOverrides, knownAccounts: knownAccounts,
    assign: assign, resolve: resolve, apply: apply
  };
})();
