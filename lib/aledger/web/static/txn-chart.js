/* ALedger transaction chart — hand-rolled SVG bar/pie of the
   filtered (or checkbox-selected) transactions. Markup:
   web.txn_chart_panel; data: GET /api/transactions/chart
   (data-chart-url + categorize/commodity/indices). Plain "c"
   toggles (no collision: accounts.js retired plain-c focus).
   Account bars/slices carry chart-link + data-account so
   chart-links.js accumulate + account-colors.js apply.
   DOM/SVG text only via textContent; icons are static. */
(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  var PALETTE = ["var(--blue)", "var(--green)", "var(--orange)",
    "var(--magenta)", "var(--cyan)", "var(--yellow)", "var(--red)", "var(--teal)", "var(--accent)"];
  var ICONS = {
    bar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true" focusable="false"><path d="M4 4v16h16"/><path d="M8 16v-5M12 16V8M16 16v-8"/></svg>',
    pie: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M12 3v9l7.8 4.5A10 10 0 1 1 12 3Z"/><path d="M15.5 2.8A10 10 0 0 1 21.2 8.5L12 12Z"/></svg>'};
  function $(id) { return document.getElementById(id); }
  var panel = $("txn-chart-panel"), toggleBtn = $("txn-chart-toggle");
  var bySel = $("txn-chart-by"), kindBtn = $("txn-chart-kind");
  var commSel = $("txn-chart-commodity"), body = $("txn-chart-body");
  var legend = $("txn-chart-legend"), scope = $("txn-chart-scope");
  var state = {data: {}, kind: "bar", override: null, seq: 0, selected: 0};
  try {
    state.data = JSON.parse($("txn-chart-data").textContent) || {};
  } catch (e) { state.data = {}; }

  function rows() {
    return Array.isArray(state.data.rows) ? state.data.rows : []; }
  function categorize() {
    return (bySel && bySel.value) || state.data.categorize || "account";
  }
  function isAccountRow(row) {
    return categorize() === "account" && !!row.account; }
  function num(row) {
    var v = parseFloat(row.value);
    return isFinite(v) ? v : 0;
  }
  function display(row) {
    return row.display != null ? String(row.display)
      : String(row.value != null ? row.value : "");
  }
  function sharePct(row, totalAbs) {
    var s = row.share != null ? parseFloat(row.share) : NaN;
    if (isFinite(s)) return s <= 1 ? s * 100 : s;
    return totalAbs > 0 ? Math.abs(num(row)) / totalAbs * 100 : 0;
  }
  function shareText(row, totalAbs) {
    return (Math.round(sharePct(row, totalAbs) * 10) / 10)
      .toString().replace(/\.0$/, "") + "%";
  }
  function fillFor(row, i) {
    /* Account rows: --acct-bg set on the <a> by
       account-colors.js inherits to the shape; palette is
       the fallback before/without it. */
    return isAccountRow(row)
      ? "var(--acct-bg, " + PALETTE[i % PALETTE.length] + ")"
      : PALETTE[i % PALETTE.length];
  }
  function drillHref(row) {
    var q = new URLSearchParams();
    ["organization", "period", "offset"].forEach(function (k) {
      var v = panel.getAttribute("data-" + k);
      if (v) q.set(k, v);
    });
    var begin = panel.getAttribute("data-begin");
    var end = panel.getAttribute("data-end");
    var month = panel.getAttribute("data-month");
    if (isAccountRow(row)) {
      q.append("account", row.account);
    } else if (categorize() === "date" && (row.begin || row.end)) {
      begin = row.begin || null; end = row.end || null; month = null;
    } else {
      q.set("search", row.label != null ? String(row.label) : "");
    }
    if (begin) q.set("begin", begin);
    if (end) q.set("end", end);
    if (!begin && !end && month) q.set("month", month);
    return "/transactions?" + q.toString();
  }
  function ariaFor(row, totalAbs) {
    return (row.label || "") + ": " + display(row) + " (" + shareText(row, totalAbs) + ") — view transactions";
  }
  function decorateLink(a, row, totalAbs) {
    a.setAttribute("href", drillHref(row));
    a.setAttribute("aria-label", ariaFor(row, totalAbs));
    a.setAttribute("tabindex", "0");
    if (isAccountRow(row)) {
      a.setAttribute("class", "chart-link txn-chart-link");
      a.setAttribute("data-account", row.account);
      ["begin", "end"].forEach(function (k) {
        var v = panel.getAttribute("data-" + k);
        if (v) a.setAttribute("data-" + k, v);
      });
    } else {
      a.setAttribute("class", "drill-link txn-chart-link");
    }
    return a;
  }
  function svgEl(name, attrs, text) {
    var el = document.createElementNS(NS, name);
    Object.keys(attrs || {}).forEach(function (k) {
      el.setAttribute(k, attrs[k]);
    });
    if (text != null) el.textContent = text;
    return el;
  }
  function truncate(text, width) {
    var max = Math.max(4, Math.floor(width / 7));
    text = String(text == null ? "" : text);
    return text.length > max ? text.slice(0, max - 1) + "…" : text;
  }

  function renderBar(list, totalAbs) {
    var width = Math.max(320, body.clientWidth || panel.clientWidth || 640);
    var labelW = Math.min(220, Math.max(104, width * 0.34));
    var valueW = width < 560 ? 104 : 150;
    var barArea = Math.max(40, width - labelW - valueW);
    var rowH = 34, height = Math.max(rowH, list.length * rowH);
    var max = list.reduce(function (m, r) {
      return Math.max(m, Math.abs(num(r)));
    }, 0);
    var svg = svgEl("svg", {class: "txn-chart-svg", viewBox: "0 0 " + width + " " + height, role: "group",
      "aria-label": "Bar chart by " + categorize()});
    list.forEach(function (row, i) {
      var y = i * rowH;
      var barW = max > 0 ? Math.abs(num(row)) / max * barArea : 0;
      var a = decorateLink(svgEl("a", {focusable: "true"}), row, totalAbs);
      a.appendChild(svgEl("title", null, ariaFor(row, totalAbs)));
      a.appendChild(svgEl("text", {class: "txn-chart-label", x: 0, y: y + 21}, truncate(row.label, labelW - 8)));
      var rect = svgEl("rect", {class: "bar txn-chart-bar", x: labelW, y: y + 6, width: Math.max(barW, 2),
        height: 20, rx: 4});
      rect.style.fill = fillFor(row, i);
      a.appendChild(rect);
      a.appendChild(svgEl("text", {class: "txn-chart-value", x: labelW + Math.max(barW, 2) + 8, y: y + 21},
        truncate(display(row) + " · " + shareText(row, totalAbs), valueW)));
      svg.appendChild(a);
    });
    body.appendChild(svg);
  }

  function slicePath(cx, cy, r, a0, a1) {
    var x0 = cx + r * Math.cos(a0), y0 = cy + r * Math.sin(a0);
    var x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
    var large = a1 - a0 > Math.PI ? 1 : 0;
    return "M" + cx + " " + cy + "L" + x0 + " " + y0 + "A" + r +
      " " + r + " 0 " + large + " 1 " + x1 + " " + y1 + "Z";
  }
  function renderPie(list, totalAbs) {
    var width = Math.max(280, body.clientWidth || panel.clientWidth || 560);
    var size = Math.min(width, 360), c = size / 2, r = c - 8;
    var svg = svgEl("svg", {class: "txn-chart-svg txn-chart-pie", viewBox: "0 0 " + size + " " + size, role: "group",
      "aria-label": "Pie chart by " + categorize()});
    var angle = -Math.PI / 2;
    list.forEach(function (row, i) {
      var frac = totalAbs > 0 ? Math.abs(num(row)) / totalAbs : 0;
      if (frac > 0) {
        var a = decorateLink(svgEl("a", {focusable: "true"}), row, totalAbs);
        a.appendChild(svgEl("title", null, ariaFor(row, totalAbs)));
        var shape = frac >= 0.999
          ? svgEl("circle", {class: "txn-chart-slice", cx: c, cy: c, r: r})
          : svgEl("path", {class: "txn-chart-slice", d: slicePath(c, c, r, angle, angle + frac * Math.PI * 2)});
        shape.style.fill = fillFor(row, i);
        a.appendChild(shape);
        svg.appendChild(a);
      }
      angle += frac * Math.PI * 2;
      var item = decorateLink(document.createElement("a"), row, totalAbs);
      item.classList.add("txn-chart-legend-item");
      var swatch = document.createElement("span");
      swatch.className = "txn-chart-swatch";
      swatch.style.background = fillFor(row, i);
      var text = document.createElement("span");
      text.textContent = (row.label || "") + " — " + display(row) + " · " + shareText(row, totalAbs);
      item.append(swatch, text);
      legend.appendChild(item);
    });
    body.appendChild(svg);
  }

  function autoKind(list) {
    /* Pie only when it reads at a glance: not a date series, 2..7 slices, and room for pie + legend. */
    return categorize() !== "date" && list.length >= 2 &&
      list.length <= 7 && panel.clientWidth >= 560 ? "pie" : "bar";
  }
  function syncCommodity() {
    if (!commSel) return;
    var list = Array.isArray(state.data.commodities)
      ? state.data.commodities.map(String) : [];
    var current = commSel.value || state.data.commodity || "";
    if (current && list.indexOf(String(current)) < 0)
      list.push(String(current));
    commSel.replaceChildren();
    list.forEach(function (c) {
      var opt = document.createElement("option");
      opt.value = c; opt.textContent = c;
      opt.selected = c === String(current);
      commSel.appendChild(opt);
    });
    commSel.hidden = list.length <= 1;
  }
  function render() {
    if (!panel || !body) return;
    var list = rows();
    var totalAbs = list.reduce(function (s, r) {
      return s + Math.abs(num(r));
    }, 0);
    state.kind = state.override || autoKind(list);
    var other = state.kind === "pie" ? "bar" : "pie";
    if (kindBtn) {
      kindBtn.innerHTML = ICONS[other];
      var tip = "Switch to " + other + " chart";
      kindBtn.setAttribute("data-tip", tip);
      kindBtn.setAttribute("aria-label", tip);
      kindBtn.setAttribute("data-kind", state.kind);
    }
    syncCommodity();
    var n = state.selected || (state.data.count != null ? state.data.count : list.length);
    if (scope) scope.textContent = (state.selected ? "Selected " : "Filtered ") + n +
      (state.data.total != null && state.data.total !== ""
        ? " · total " + state.data.total : "");
    body.replaceChildren();
    if (legend) legend.replaceChildren();
    if (!list.length) {
      var empty = document.createElement("p");
      empty.className = "txn-chart-empty";
      empty.textContent = "No transactions to chart.";
      body.appendChild(empty);
      return;
    }
    if (state.kind === "pie") renderPie(list, totalAbs);
    else renderBar(list, totalAbs);
  }

  function selectedIndices() {
    return Array.prototype.slice.call( document.querySelectorAll(".txn-select:checked"))
      .map(function (box) { return box.value; })
      .filter(function (v) { return /^\d+$/.test(v); });
  }
  function refresh() {
    if (!panel) return Promise.resolve();
    var indices = selectedIndices();
    state.selected = indices.length;
    var url = new URL(panel.getAttribute("data-chart-url") || "/api/transactions/chart", location.origin);
    url.searchParams.set("categorize", categorize());
    if (commSel && commSel.value)
      url.searchParams.set("commodity", commSel.value);
    if (indices.length)
      url.searchParams.set("indices", indices.join(","));
    var seq = ++state.seq;
    var path = url.pathname + "?" + url.searchParams.toString();
    if (!window.hlApi) { render(); return Promise.resolve(); }
    return window.hlApi("GET", path).then(function (data) {
      if (seq !== state.seq) return; /* stale response */
      if (data && typeof data === "object") state.data = data;
      render();
    }).catch(function (err) {
      if (seq !== state.seq) return;
      render(); /* keep last good / initial chart */
      if (scope) scope.textContent = "Chart failed to load: " + (err && err.message || err);
      if (window.hlToast) window.hlToast("Chart failed to load", true);
    });
  }
  function setOpen(open) {
    if (!panel) return;
    panel.hidden = !open;
    if (toggleBtn) {
      toggleBtn.setAttribute("aria-expanded", String(open));
      var tip = (open ? "Hide" : "Show") + " transaction chart (C)";
      toggleBtn.setAttribute("data-tip", tip);
      toggleBtn.setAttribute("aria-label", tip);
    }
    if (open) { render(); refresh(); }
  }
  function isOpen() { return !!panel && !panel.hidden; }

  if (toggleBtn) toggleBtn.addEventListener("click", function () {
    setOpen(!isOpen());
  });
  [bySel, commSel].forEach(function (sel) {
    if (sel) sel.addEventListener("change", function () {
      state.override = null; /* re-apply the auto-kind rule */
      if (isOpen()) refresh();
    });
  });
  if (kindBtn) kindBtn.addEventListener("click", function () {
    state.override = state.kind === "pie" ? "bar" : "pie";
    render();
  });
  var debounce = null;
  document.addEventListener("change", function (ev) {
    if (!isOpen() || !ev.target.classList || !ev.target.classList.contains("txn-select")) return;
    clearTimeout(debounce);
    debounce = setTimeout(refresh, 150);
  });
  window.addEventListener("resize", function () {
    if (!isOpen() || state.override) return;
    clearTimeout(debounce);
    debounce = setTimeout(render, 150);
  });
  document.addEventListener("keydown", function (ev) {
    if (!toggleBtn || ev.altKey || ev.ctrlKey || ev.metaKey) return;
    if (ev.key !== "c" && ev.key !== "C") return;
    var typing = window.hlKeys ? window.hlKeys.isTyping(ev.target)
      : /^(input|textarea|select)$/i.test(ev.target.tagName || "") || ev.target.isContentEditable;
    if (typing) return;
    var help = $("help-overlay"), entry = $("entry-panel");
    if ((help && help.classList.contains("open")) || (entry && entry.classList.contains("open"))) return;
    ev.preventDefault();
    setOpen(!isOpen());
  });
  render(); /* initial JSON: kind icon + scope before first open */
  window.hlTxnChart = {
    open: function () { setOpen(true); },
    close: function () { setOpen(false); },
    toggle: function () { setOpen(!isOpen()); },
    refresh: refresh
  };
})();
