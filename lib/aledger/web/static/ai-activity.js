"use strict";
/* ai-activity.js — global "using AI" icon + cancellable AI calls.
   Icon in the status bar: hidden idle, visible + glowing green
   while any AI operation runs (chat, suggestion, auto-assign
   job, Rules Ask AI, import AI, endpoint test/browse). Click /
   Enter / Space cancels: one operation directly, several after
   a confirm naming them. Synchronous calls carry an
   ai_operation_id so the server abandons the in-flight attempt
   too — cancel writes nothing partial. Failover events from
   responses become passive bottom-right status popups naming
   what failed and what is tried next; success names the
   endpoint/model used, subtly. */
(function () {
  var ops = new Map(), seq = 0, seenEvents = new Set();
  function btn() { return document.getElementById("ai-activity"); }
  function org() {
    return new URLSearchParams(location.search).get("organization") ||
      document.body.dataset.organization || "";
  }
  function render() {
    var b = btn(); if (!b) return;
    var n = ops.size;
    b.hidden = n === 0;
    b.classList.toggle("ai-running", n > 0);
    var label = n === 1 ? "Using AI — click to cancel"
      : "Using AI (" + n + " operations) — click to cancel";
    b.setAttribute("aria-label", label);
    b.title = label;
    var count = b.querySelector(".ai-activity-count");
    if (count) count.textContent = n > 1 ? String(n) : "";
  }
  function register(label, cancel) {
    var id = ++seq;
    ops.set(id, { label: label || "AI operation", cancel: cancel });
    render();
    return function done() { ops.delete(id); render(); };
  }
  function cancelAll() {
    var list = Array.from(ops.values());
    if (!list.length) return;
    if (list.length > 1 && !window.confirm(
        "Cancel " + list.length + " running AI operations?\n" +
        list.map(function (o) { return "• " + o.label; }).join("\n")))
      return;
    list.forEach(function (o) {
      try { o.cancel(); } catch (e) { /* already finished */ }
    });
    if (window.hlStatus) hlStatus.show("AI cancelled", "info");
  }
  function notify(data) {
    if (!data || !window.hlStatus) return;
    (data.ai_events || []).forEach(function (ev) {
      var key = (ev.from || "") + ">" + (ev.to || "") + ":" +
        (ev.code || "");
      if (seenEvents.has(key)) return;
      seenEvents.add(key);
      setTimeout(function () { seenEvents.delete(key); }, 30000);
      hlStatus.show(ev.message, "info");
    });
    if (data.ai_used && (data.ai_events || []).length)
      hlStatus.show("AI answered by " + data.ai_used.name +
        " (" + data.ai_used.model + ")", "info");
  }
  function newOpId() {
    var bytes = new Uint8Array(16);
    (window.crypto || {}).getRandomValues ?
      crypto.getRandomValues(bytes) :
      bytes.forEach(function (_, i) {
        bytes[i] = Math.floor(Math.random() * 256); });
    return Array.from(bytes, function (b) {
      return b.toString(16).padStart(2, "0"); }).join("");
  }
  /* POST JSON AI call with icon + server-side cancel + popups.
     Resolves parsed body; rejects Error with .code/.hint/.data. */
  function api(path, body, label) {
    var ctrl = new AbortController(), opId = newOpId();
    var payload = Object.assign({}, body || {},
      { ai_operation_id: opId });
    if (!payload.organization && org())
      payload.organization = org();
    var done = register(label, function () {
      ctrl.abort();
      fetch("/api/ai/operations/" + opId + "/cancel", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ organization: payload.organization })
      }).catch(function () {});
    });
    return fetch(path, {
      method: "POST", signal: ctrl.signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (r) {
      return r.json().catch(function () { return {}; })
        .then(function (data) {
          notify(data);
          if (!r.ok) {
            var err = new Error(data.message || data.error ||
              ("HTTP " + r.status));
            err.code = data.code || data.error || "";
            err.hint = data.hint || ""; err.data = data;
            throw err;
          }
          return data;
        });
    }).catch(function (err) {
      if (err && err.name === "AbortError") {
        var cancelled = new Error("AI operation cancelled");
        cancelled.code = "ai-cancelled";
        throw cancelled;
      }
      throw err;
    }).finally(done);
  }
  document.addEventListener("DOMContentLoaded", function () {
    var b = btn();
    if (b) b.addEventListener("click", cancelAll);
    render();
  });
  window.hlAiActivity = {
    register: register, api: api, notify: notify,
    cancelAll: cancelAll,
    running: function () { return ops.size; }
  };
})();
