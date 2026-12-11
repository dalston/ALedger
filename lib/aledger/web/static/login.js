/* Login form — POST token as JSON, cookie set by server. */
(function () {
  "use strict";
  document.getElementById("f").addEventListener("submit",
    function (e) {
      e.preventDefault();
      var token = document.getElementById("t").value;
      fetch("/login", {method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({token: token})})
        .then(function (r) {
          if (r.ok) { location.href = "/"; }
          else {
            document.getElementById("err").textContent =
              "Wrong token — try again.";
          }
        })
        .catch(function () {
          document.getElementById("err").textContent =
            "Sign-in failed — is the server running?";
        });
    });
})();
