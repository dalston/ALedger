/* Quick Entry slide-over — original POC workflow:
   date/description/amount/category/from/note, live preview,
   Save (Ctrl+Enter) and Save & Continue, undo toast. */
(function () {
  "use strict";
  var panel = document.getElementById("entry-panel");
  if (!panel) return;
  function $(id) { return document.getElementById(id); }
  function open() {
    panel.classList.add("open");
    if (!$("entry-date").value) {
      $("entry-date").value = new Date().toISOString().slice(0, 10);
    }
    $("entry-desc").focus();
    preview();
  }
  function close() {
    panel.classList.remove("open");
    var btn = $("entry-open");
    if (btn) btn.focus();
  }
  var openBtn = $("entry-open");
  if (openBtn) openBtn.addEventListener("click", open);
  $("entry-close").addEventListener("click", close);
  function draft() {
    return {
      date: $("entry-date").value,
      description: $("entry-desc").value.trim(),
      amount: $("entry-amount").value.trim(),
      account: $("entry-category").value.trim(),
      from_account: $("entry-from").value.trim(),
      tag: $("entry-note").value.trim()
    };
  }
  function preview() {
    var d = draft();
    $("entry-preview").textContent =
      (d.date || "YYYY-MM-DD") + " " + (d.description || "…") +
      (d.tag ? "  ; tag:" + d.tag : "") + "\n" +
      "    " + (d.account || "expenses:…") + "  " +
      (d.amount || "0.00") + "\n" +
      "    " + (d.from_account || "assets:bank:checking");
  }
  ["entry-date", "entry-desc", "entry-amount", "entry-category",
   "entry-from", "entry-note"].forEach(function (id) {
    $(id).addEventListener("input", preview);
  });
  function save(continueOpen) {
    var d = draft();
    var body = {organization: window.hlOrg(),
      description: d.description, account: d.account,
      amount: d.amount};
    if (d.date) body.date = d.date;
    if (d.from_account) body.from_account = d.from_account;
    if (d.tag) body.tags = [d.tag];
    $("entry-errors").textContent = "";
    window.hlApi("POST", "/api/entry", body).then(function () {
      window.hlToast("Entry saved.");
      if (continueOpen) {
        $("entry-desc").value = "";
        $("entry-amount").value = "";
        $("entry-note").value = "";
        preview();
        $("entry-desc").focus();
      } else {
        close();
        location.reload();
      }
    }).catch(function (e) {
      $("entry-errors").textContent = e.message;
      window.hlToast(e.message, true);
    });
  }
  $("entry-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    save(false);
  });
  $("entry-save-continue").addEventListener("click", function () {
    save(true);
  });
  panel.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) {
      ev.preventDefault();
      save(false);
    }
  });
})();
