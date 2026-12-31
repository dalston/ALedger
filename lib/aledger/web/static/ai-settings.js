"use strict";
/* ai-settings.js — Settings -> AI: endpoint priority list.
   Rows are draggable (mouse/touch handle, Alt+Up/Down, or
   up/down buttons) to establish priority: first enabled row is
   primary. The fallback checkbox on each row AFTER the first
   designates it for automatic failover; unchecked rows are
   never tried automatically. "Use now" quick-switches an
   endpoint to primary and saves immediately. Model browse
   fills a datalist from /api/tags (Test connection); a
   suggested model is offered, never silently selected.
   Viewer: view-only (server enforces write ACL on save/test). */
(function () {
  var state = { endpoints: [], presets: [], enabled: true,
                canWrite: false, dirty: false, loaded: false };
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function root() { return document.getElementById("ai-settings"); }
  function org() {
    return new URLSearchParams(location.search)
      .get("organization") || document.body.dataset.organization || "";
  }
  function status(msg, kind) {
    if (window.hlStatus) hlStatus.show(msg, kind || "info");
    var s = document.getElementById("ai-settings-status");
    if (s) s.textContent = msg;
  }
  function markDirty() {
    state.dirty = true;
    var save = document.getElementById("ai-settings-save");
    if (save) save.hidden = !state.canWrite;
  }
  function slug(name, taken) {
    var base = (name || "endpoint").toLowerCase()
      .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") ||
      "endpoint", id = base, n = 2;
    while (taken.has(id)) id = base + "-" + (n++);
    return id;
  }
  function roleOf(i) {
    var firstEnabled = state.endpoints.findIndex(
      function (e) { return e.enabled; });
    if (i === firstEnabled) return "Primary";
    return state.endpoints[i].fallback ? "Fallback" : "Standby";
  }
  function move(i, delta) {
    var j = i + delta;
    if (j < 0 || j >= state.endpoints.length) return;
    var tmp = state.endpoints[i];
    state.endpoints[i] = state.endpoints[j];
    state.endpoints[j] = tmp;
    if (j === 0) state.endpoints[0].fallback = false;
    markDirty(); render();
    var handle = root().querySelectorAll(".ai-ep-handle")[j];
    if (handle) handle.focus();
  }
  function field(labelText, input) {
    var wrap = el("label", "ai-ep-field");
    wrap.appendChild(el("span", null, labelText));
    wrap.appendChild(input);
    return wrap;
  }
  function textInput(value, oninput, attrs) {
    var input = el("input");
    input.type = "text"; input.value = value || "";
    input.disabled = !state.canWrite;
    Object.assign(input, attrs || {});
    input.addEventListener("input", function () {
      oninput(input.value); markDirty(); });
    return input;
  }
  function render() {
    var box = root(); if (!box) return;
    box.textContent = "";
    var head = el("div", "ai-settings-head");
    var enabledLabel = el("label", "ai-enabled");
    var enabledBox = el("input"); enabledBox.type = "checkbox";
    enabledBox.checked = state.enabled;
    enabledBox.disabled = !state.canWrite;
    enabledBox.addEventListener("change", function () {
      state.enabled = enabledBox.checked; markDirty(); });
    enabledLabel.append(enabledBox,
      el("span", null, "AI enabled"));
    head.appendChild(enabledLabel);
    var save = el("button", null, "Save AI settings");
    save.type = "button"; save.id = "ai-settings-save";
    save.hidden = !(state.dirty && state.canWrite);
    save.addEventListener("click", function () { saveAll(); });
    head.appendChild(save);
    box.appendChild(head);
    box.appendChild(el("p", "ai-settings-note",
      "Drag rows (or Alt+↑/↓) to set priority. First enabled " +
      "is primary; tick Fallback on later rows to allow " +
      "automatic failover to them — unticked rows are never " +
      "tried automatically. Saved to " +
      "$ALEDGER_DATA/config/aledger.yaml."));
    if (!state.canWrite)
      box.appendChild(el("p", "ai-settings-note",
        "View only: owner/editor can change AI settings."));
    var list = el("div", "ai-ep-list");
    state.endpoints.forEach(function (entry, i) {
      list.appendChild(row(entry, i));
    });
    box.appendChild(list);
    var actions = el("div", "ai-settings-actions");
    var add = el("button", null, "+ Add custom endpoint");
    add.type = "button"; add.disabled = !state.canWrite;
    add.addEventListener("click", function () {
      var taken = new Set(state.endpoints.map(
        function (e) { return e.id; }));
      state.endpoints.push({
        id: slug("custom endpoint", taken),
        name: "Custom endpoint", endpoint: "http://127.0.0.1:11434",
        model: "", enabled: true, fallback: false, timeout: 120 });
      markDirty(); render();
    });
    actions.appendChild(add);
    state.presets.forEach(function (preset) {
      if (state.endpoints.some(function (e) {
        return e.endpoint === preset.endpoint; })) return;
      var b = el("button", null, "+ Add " + preset.name);
      b.type = "button"; b.disabled = !state.canWrite;
      b.addEventListener("click", function () {
        state.endpoints.push(Object.assign({}, preset, {
          enabled: true, fallback: false, timeout: 120 }));
        markDirty(); render();
      });
      actions.appendChild(b);
    });
    box.appendChild(actions);
    var statusLine = el("p", null, "");
    statusLine.id = "ai-settings-status";
    statusLine.setAttribute("role", "status");
    statusLine.setAttribute("aria-live", "polite");
    box.appendChild(statusLine);
  }
  function row(entry, i) {
    var card = el("div", "ai-ep-card");
    card.dataset.index = i;
    var top = el("div", "ai-ep-top");
    var handle = el("button", "ai-ep-handle", "⠿");
    handle.type = "button";
    handle.draggable = state.canWrite;
    handle.disabled = !state.canWrite;
    handle.title = "Drag to reorder priority (Alt+↑/↓)";
    handle.setAttribute("aria-label",
      "Reorder " + entry.name + " (drag, or Alt+Up/Down)");
    handle.addEventListener("keydown", function (ev) {
      if (!ev.altKey) return;
      if (ev.key === "ArrowUp") { ev.preventDefault(); move(i, -1); }
      if (ev.key === "ArrowDown") { ev.preventDefault(); move(i, 1); }
    });
    handle.addEventListener("dragstart", function (ev) {
      ev.dataTransfer.setData("text/plain", String(i));
      ev.dataTransfer.effectAllowed = "move";
      card.classList.add("ai-ep-dragging");
    });
    handle.addEventListener("dragend", function () {
      card.classList.remove("ai-ep-dragging"); });
    card.addEventListener("dragover", function (ev) {
      ev.preventDefault(); card.classList.add("ai-ep-drop"); });
    card.addEventListener("dragleave", function () {
      card.classList.remove("ai-ep-drop"); });
    card.addEventListener("drop", function (ev) {
      ev.preventDefault(); card.classList.remove("ai-ep-drop");
      var from = parseInt(ev.dataTransfer.getData("text/plain"), 10);
      if (isNaN(from) || from === i) return;
      var moved = state.endpoints.splice(from, 1)[0];
      state.endpoints.splice(i, 0, moved);
      if (state.endpoints[0]) state.endpoints[0].fallback = false;
      markDirty(); render();
    });
    top.appendChild(handle);
    top.appendChild(el("span", "ai-ep-role",
      (i + 1) + ". " + roleOf(i)));
    var useNow = el("button", "ai-ep-use", "Use now");
    useNow.type = "button";
    useNow.disabled = !state.canWrite || roleOf(i) === "Primary";
    useNow.title = "Make primary now (saves immediately)";
    useNow.addEventListener("click", function () {
      entry.enabled = true;
      state.endpoints.splice(i, 1);
      state.endpoints.unshift(entry);
      entry.fallback = false;
      render(); saveAll("Now using " + entry.name + " as primary");
    });
    top.appendChild(useNow);
    var up = el("button", null, "↑"), down = el("button", null, "↓");
    up.type = down.type = "button";
    up.disabled = !state.canWrite || i === 0;
    down.disabled = !state.canWrite ||
      i === state.endpoints.length - 1;
    up.setAttribute("aria-label", "Move " + entry.name + " up");
    down.setAttribute("aria-label", "Move " + entry.name + " down");
    up.addEventListener("click", function () { move(i, -1); });
    down.addEventListener("click", function () { move(i, 1); });
    top.append(up, down);
    card.appendChild(top);
    var nameInput = textInput(entry.name, function (v) {
      entry.name = v; });
    card.appendChild(field("Name", nameInput));
    var urlInput = textInput(entry.endpoint, function (v) {
      entry.endpoint = v; },
      { inputMode: "url", spellcheck: false });
    if (entry.env_endpoint) {
      urlInput.disabled = true;
      urlInput.title = "Overridden by ALEDGER_OLLAMA_HOST " +
        "(container/refresh); edit there";
    }
    card.appendChild(field("Endpoint URL", urlInput));
    if (entry.via_bridge_proxy) {
      card.appendChild(el("p", "ai-ep-route",
        "Container route: via bridge proxy " +
        (entry.route_endpoint || "") +
        " (real endpoint above; refresh.sh manages it)"));
    }
    var modelInput = textInput(entry.model, function (v) {
      entry.model = v; }, { spellcheck: false });
    if (entry.env_model) {
      modelInput.disabled = true;
      modelInput.title = "Overridden by ALEDGER_OLLAMA_MODEL";
    }
    var listId = "ai-models-" + entry.id;
    modelInput.setAttribute("list", listId);
    var datalist = el("datalist"); datalist.id = listId;
    var modelWrap = field("Model", modelInput);
    modelWrap.appendChild(datalist);
    card.appendChild(modelWrap);
    var toggles = el("div", "ai-ep-toggles");
    var enabledLabel = el("label");
    var enabledBox = el("input"); enabledBox.type = "checkbox";
    enabledBox.checked = !!entry.enabled;
    enabledBox.disabled = !state.canWrite;
    enabledBox.addEventListener("change", function () {
      entry.enabled = enabledBox.checked; markDirty(); render(); });
    enabledLabel.append(enabledBox, el("span", null, "Enabled"));
    toggles.appendChild(enabledLabel);
    if (i > 0) {
      var fbLabel = el("label");
      var fbBox = el("input"); fbBox.type = "checkbox";
      fbBox.checked = !!entry.fallback;
      fbBox.disabled = !state.canWrite;
      fbBox.addEventListener("change", function () {
        entry.fallback = fbBox.checked; markDirty(); render(); });
      fbLabel.append(fbBox, el("span", null,
        "Fallback (try automatically if earlier fails)"));
      toggles.appendChild(fbLabel);
    }
    var timeoutInput = el("input");
    timeoutInput.type = "number"; timeoutInput.min = "1";
    timeoutInput.max = "600"; timeoutInput.value = entry.timeout;
    timeoutInput.disabled = !state.canWrite;
    timeoutInput.addEventListener("input", function () {
      entry.timeout = parseInt(timeoutInput.value, 10) || 120;
      markDirty(); });
    toggles.appendChild(field("Timeout (s)", timeoutInput));
    card.appendChild(toggles);
    var verdict = el("p", "ai-ep-verdict", "");
    verdict.setAttribute("role", "status");
    var buttons = el("div", "ai-ep-buttons");
    var test = el("button", null, "Test / browse models");
    test.type = "button"; test.disabled = !state.canWrite;
    test.addEventListener("click", function () {
      test.disabled = true;
      verdict.textContent = "Testing " + entry.endpoint + " …";
      hlAiActivity.api("/api/ai/endpoints/test", {
        endpoint: entry.endpoint, model: entry.model,
        refresh: true }, "Testing " + entry.name)
        .then(function (data) {
          datalist.textContent = "";
          (data.models || []).forEach(function (m) {
            var opt = el("option"); opt.value = m;
            datalist.appendChild(opt); });
          verdict.textContent = data.message +
            (data.models && data.models.length ?
              " Models: " + data.models.join(", ") : "") +
            (data.hint ? " Hint: " + data.hint : "");
          if (data.suggested_model && !entry.model) {
            var use = el("button", null,
              "Use suggested " + data.suggested_model);
            use.type = "button";
            use.addEventListener("click", function () {
              entry.model = data.suggested_model;
              modelInput.value = entry.model;
              markDirty(); use.remove(); });
            verdict.appendChild(document.createTextNode(" "));
            verdict.appendChild(use);
          }
        }).catch(function (err) {
          verdict.textContent = err.code === "ai-cancelled" ?
            "Test cancelled." :
            "Test failed: " + err.message +
            (err.hint ? " Hint: " + err.hint : "");
        }).finally(function () { test.disabled = !state.canWrite; });
    });
    buttons.appendChild(test);
    var dup = el("button", null, "Duplicate");
    dup.type = "button"; dup.disabled = !state.canWrite;
    dup.addEventListener("click", function () {
      var taken = new Set(state.endpoints.map(
        function (e) { return e.id; }));
      var copy = Object.assign({}, entry, {
        id: slug(entry.name + " copy", taken),
        name: entry.name + " copy", fallback: false });
      delete copy.env_endpoint; delete copy.env_model;
      delete copy.route_endpoint; delete copy.via_bridge_proxy;
      delete copy.proxy_port; delete copy.tls_hostname;
      state.endpoints.splice(i + 1, 0, copy);
      markDirty(); render();
    });
    buttons.appendChild(dup);
    var del = el("button", null, "Delete");
    del.type = "button";
    del.disabled = !state.canWrite || state.endpoints.length < 2;
    del.addEventListener("click", function () {
      if (!window.confirm("Delete endpoint " + entry.name + "?"))
        return;
      state.endpoints.splice(i, 1);
      if (state.endpoints[0]) state.endpoints[0].fallback = false;
      markDirty(); render();
    });
    buttons.appendChild(del);
    card.appendChild(buttons);
    card.appendChild(verdict);
    return card;
  }
  function saveAll(doneMsg) {
    var payload = {
      organization: org(), enabled: state.enabled,
      endpoints: state.endpoints.map(function (e) {
        return { id: e.id, name: e.name, endpoint: e.endpoint,
                 model: e.model, enabled: !!e.enabled,
                 fallback: !!e.fallback,
                 timeout: e.timeout || 120 }; }) };
    return fetch("/api/ai/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (r) {
      return r.json().catch(function () { return {}; })
        .then(function (data) {
          if (!r.ok) throw new Error(
            (data.error || "save failed") +
            (data.hint ? " — " + data.hint : ""));
          adopt(data);
          status(doneMsg || "AI settings saved", "info");
        });
    }).catch(function (err) {
      status("AI settings not saved: " + err.message, "error");
      render();
    });
  }
  function adopt(data) {
    state.endpoints = data.endpoints || [];
    state.presets = data.presets || [];
    state.enabled = data.enabled !== false;
    state.canWrite = !!data.can_write;
    state.dirty = false; state.loaded = true;
    render();
  }
  function load() {
    if (state.loaded || !root()) return;
    fetch("/api/ai/settings?organization=" +
          encodeURIComponent(org()))
      .then(function (r) { return r.json(); })
      .then(adopt)
      .catch(function () {
        status("Could not load AI settings", "error"); });
  }
  document.addEventListener("DOMContentLoaded", function () {
    load();
    document.querySelectorAll("[data-settings-tab]").forEach(
      function (tab) {
        tab.addEventListener("click", function () {
          if (tab.dataset.settingsTab === "ai") load(); });
      });
  });
  window.hlAiSettings = { load: load, _state: state };
})();
