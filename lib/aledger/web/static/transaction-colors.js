/* Settings -> Appearance -> Transaction Colors.
   Top-level accounts always listed; any account can get an
   index override. Overrides are personal appearance:
   localStorage, any signed-in user incl. viewer, applied
   immediately, by index across themes. */
(function () {
  "use strict";
  var host = document.getElementById("txn-colors");
  var AC = window.hlAccountColors;
  if (!host || !AC) return;
  var openFor = null;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function rows() {
    var ov = AC.overrides(), names = {};
    AC.TOPS.forEach(function (t) { names[t] = true; });
    AC.knownAccounts().forEach(function (a) {
      names[a.split(":")[0].toLowerCase()] = true;
    });
    Object.keys(ov).forEach(function (a) { names[a] = true; });
    return Object.keys(names).sort();
  }
  function current(name, ov, assignments) {
    return AC.resolve(name, assignments, ov);
  }
  function render() {
    var ov = AC.overrides(), pal = AC.palette(AC.theme());
    var assignments = AC.assign(AC.knownAccounts(), ov);
    host.textContent = "";
    rows().forEach(function (name) {
      var c = current(name, ov, assignments);
      var entry = pal[c.index % AC.SIZE];
      var row = el("div", "txn-color-row");
      row.appendChild(el("span", "txn-color-name", name));
      var preview = el("button", "txn-color-preview",
        name + " · " + c.index);
      preview.type = "button";
      preview.style.background = entry.bg;
      preview.style.color = entry.fg;
      if (c.bold) preview.style.fontWeight = "700";
      preview.title = "Choose colour index for " + name;
      preview.setAttribute("aria-expanded",
        String(openFor === name));
      preview.addEventListener("click", function () {
        openFor = openFor === name ? null : name;
        render();
      });
      row.appendChild(preview);
      var boldLabel = el("label", null);
      var bold = document.createElement("input");
      bold.type = "checkbox"; bold.checked = !!c.bold;
      bold.addEventListener("change", function () {
        var o = AC.overrides();
        o[name] = {index: c.index, bold: bold.checked};
        AC.saveOverrides(o); AC.apply(); render();
      });
      boldLabel.append(bold, document.createTextNode(" bold"));
      row.appendChild(boldLabel);
      if (ov[name]) {
        var reset = el("button", null, "Reset to auto");
        reset.type = "button";
        reset.addEventListener("click", function () {
          var o = AC.overrides();
          delete o[name];
          AC.saveOverrides(o); AC.apply(); render();
        });
        row.appendChild(reset);
      }
      host.appendChild(row);
      if (openFor === name) {
        var grid = el("div", "txn-swatch-grid");
        grid.setAttribute("role", "group");
        grid.setAttribute("aria-label",
          "Colour index for " + name);
        pal.forEach(function (p) {
          var s = el("button", "txn-swatch", String(p.index));
          s.type = "button";
          s.style.background = p.bg;
          s.style.color = p.fg;
          s.title = name + " colour index " + p.index;
          s.setAttribute("aria-pressed",
            String(p.index === c.index));
          s.addEventListener("click", function () {
            var o = AC.overrides();
            o[name] = {index: p.index, bold: !!c.bold};
            AC.saveOverrides(o); AC.apply(); render();
          });
          grid.appendChild(s);
        });
        host.appendChild(grid);
      }
    });
    /* Add any account */
    var addRow = el("div", "txn-color-row");
    var input = document.createElement("input");
    input.placeholder = "Add account override…";
    input.setAttribute("list", "txn-color-accounts");
    input.setAttribute("aria-label", "Account to override");
    var list = document.createElement("datalist");
    list.id = "txn-color-accounts";
    AC.knownAccounts().forEach(function (a) {
      var o = document.createElement("option");
      o.value = a; list.appendChild(o);
    });
    var add = el("button", null, "+ Add");
    add.type = "button";
    add.addEventListener("click", function () {
      var name = input.value.trim();
      if (!name) return;
      var o = AC.overrides();
      if (!o[name]) {
        var c = current(name, o,
          AC.assign(AC.knownAccounts(), o));
        o[name] = {index: c.index, bold: !!c.bold};
        AC.saveOverrides(o);
      }
      openFor = name; AC.apply(); render();
    });
    addRow.append(input, list, add);
    host.appendChild(addRow);
    /* Export / reset */
    var tools = el("div", "txn-color-row");
    var exp = el("button", null, "Export overrides");
    exp.type = "button";
    exp.addEventListener("click", function () {
      var blob = new Blob(
        [JSON.stringify(AC.overrides(), null, 2)],
        {type: "application/json"});
      var a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "aledger-account-colors.json";
      a.click();
      URL.revokeObjectURL(a.href);
    });
    var resetAll = el("button", null, "Reset all colours");
    resetAll.type = "button";
    resetAll.addEventListener("click", function () {
      AC.saveOverrides({}); openFor = null;
      AC.apply(); render();
    });
    tools.append(exp, resetAll);
    host.appendChild(tools);
  }
  render();
  new MutationObserver(function () { render(); }).observe(
    document.documentElement,
    {attributes: true, attributeFilter: ["class"]});
  var resetWidths = document.getElementById("reset-col-widths");
  if (resetWidths) resetWidths.addEventListener("click",
    function () {
      if (window.hlColumns) window.hlColumns.resetAll();
    });
})();
