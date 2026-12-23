/* Agent chat (right panel): POST /api/agent {question, history:[{role,content}]} -> {answer,
   proposals:[{type:assign|rule,...}], applied:false}.
   Proposals NEVER apply: Use only navigates/prefills (assign) or copies (rule) for human review.
   History: memory + sessionStorage, per organization. */ (function () { "use strict";
  var box = document.getElementById("agent-messages");
  var input = document.getElementById("agent-input");
  var submit = document.getElementById("agent-submit"); if (!box || !input || !submit) return;
  var A = window.hlApp || {}, org = A.org || ""; var toast = A.toast || function () {};
  var KEY = "aledger-agent-history:" + org; var history = [];
  try { history = JSON.parse(sessionStorage.getItem(KEY)) || []; } catch (e) { history = []; }
  var controller = null;
  function save() { history = history.slice(-20);
    try { sessionStorage.setItem(KEY, JSON.stringify(history)); } catch (e) {} }
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls;
    if (text != null) n.textContent = text; return n; } function copyText(text, done) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () {
        toast("Copy failed — select the text manually", true); });
    } else toast("Copy unavailable in this browser", true); } function proposalChip(p) {
    var chip = el("span", "agent-proposal"); var label = p.type === "rule" ?
      "Rule: " + (p.pattern || p.description_contains || "") + " → " + (p.account || "") :
      "Assign " + (p.description_contains || "matching") + " → " + (p.account || "");
    chip.append(el("span", null, label + (p.rationale ? " (" + p.rationale + ")" : "")));
    var use = el("button", null, "Use"); use.type = "button";
    use.title = "Review only — never applies itself";
    use.addEventListener("click", function () { if (p.type === "rule") {
        copyText((p.pattern || p.description_contains || "") +
          " -> " + (p.account || ""), function () {
          toast("Rule copied — paste it in Rules (8) to review"); });
        var link = el("a", null, "Open Rules");
        link.href = "/rules?organization=" + encodeURIComponent(org); chip.append(link); } else {
        try { sessionStorage.setItem("aledger-assign-proposal",
          JSON.stringify({account: p.account || "",
            description_contains: p.description_contains || ""})); } catch (e) {}
        toast("Opening Accounts — proposal prefilled, not applied");
        var q = new URLSearchParams(location.search); q.set("organization", org);
        if (p.description_contains) q.set("search", p.description_contains);
        q.set("uncategorized", "1"); location.href = "/accounts?" + q.toString(); } });
    var dismiss = el("button", null, "Dismiss"); dismiss.type = "button";
    dismiss.addEventListener("click", function () { chip.remove(); }); chip.append(use, dismiss);
    return chip;
  }
  function renderMessage(role, content, proposals) {
    var msg = el("div", "agent-msg" + (role === "user" ? " user" : "")); if (role === "assistant") {
      var copy = el("button", "agent-copy", "Copy answer"); copy.type = "button";
      copy.addEventListener("click", function () {
        copyText(content, function () { toast("Answer copied"); }); }); msg.append(copy); }
    msg.append(el("span", null, (role === "user" ? "You: " : "") + content));
    if (proposals && proposals.length) { var wrap = el("div", "agent-proposals");
      proposals.forEach(function (p) { wrap.append(proposalChip(p)); }); msg.append(wrap); }
    box.append(msg); msg.scrollIntoView({block: "nearest"}); return msg; }
  function renderError(err) { var msg = el("div", "agent-msg error");
    var text = err.message || "Agent request failed"; if (err.code) text += " [" + err.code + "]";
    if (err.hint) text += " — " + err.hint; msg.textContent = text; box.append(msg); }
  history.forEach(function (m) { renderMessage(m.role, m.content); }); function setBusy(busy) {
    var status = document.getElementById("agent-status"); if (status) status.hidden = !busy;
    submit.disabled = busy;
  }
  function ask(question) { question = (question || "").trim(); if (!question || controller) return;
    renderMessage("user", question); var prior = history.slice();
    history.push({role: "user", content: question}); save(); input.value = "";
    controller = new AbortController(); setBusy(true); fetch("/api/agent", {method: "POST",
      headers: {"Content-Type": "application/json"}, signal: controller.signal,
      body: JSON.stringify({organization: org, question: question, history: prior})})
      .then(function (r) { return r.json().catch(function () { return {}; }) .then(function (data) {
            if (!r.ok) { var err = new Error(data.error || data.message ||
                ("request failed: " + r.status)); err.code = data.code || "";
              err.hint = data.hint || ""; throw err; } return data; }); }) .then(function (data) {
        var answer = data.answer || "(no answer)";
        renderMessage("assistant", answer, data.proposals || []);
        history.push({role: "assistant", content: answer}); save(); }) .catch(function (err) {
        if (err && err.name === "AbortError") { renderError({message: "Cancelled."});
        } else renderError(err || {}); }) .then(function () { controller = null; setBusy(false); });
  }
  submit.addEventListener("click", function () { ask(input.value); });
  input.addEventListener("keydown", function (ev) { if (ev.key === "Enter" && !ev.shiftKey) {
      ev.preventDefault(); ask(input.value); } /* Shift+Enter: newline */ });
  var cancel = document.getElementById("agent-cancel");
  if (cancel) cancel.addEventListener("click", function () { if (controller) controller.abort(); });
  var clear = document.getElementById("agent-clear");
  if (clear) clear.addEventListener("click", function () {
    history = []; save(); box.replaceChildren(); toast("Agent conversation cleared"); });
  document.querySelectorAll("[data-agent-prompt]").forEach(function (chip) {
    chip.addEventListener("click", function () { ask(chip.getAttribute("data-agent-prompt")); });
  });
})();
