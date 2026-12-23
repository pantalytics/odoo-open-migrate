// The sign-in page with one shared password (server/password.py). ui.js has the pieces.
"use strict";

(function signin() {
  const form = document.querySelector("form");
  const input = document.getElementById("password");
  const error = document.getElementById("error");
  const button = form.querySelector("button");
  const next = new URLSearchParams(location.search).get("next") || "/";

  const say = (text) => {
    error.textContent = text;
    if (text) input.setAttribute("aria-invalid", "true"); else input.removeAttribute("aria-invalid");
  };

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (button.disabled) return;
    button.disabled = true; say("");
    let data = {}, ok = false;
    try {
      const r = await fetch("/auth/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: input.value, next }),
      });
      ok = r.ok;
      data = await r.json().catch(() => ({}));
    } catch { data = { detail: navigator.onLine ? NO_ANSWER : OFFLINE }; }
    // The server checked that `next` is on this site; the job (#job=) stays in the URL.
    if (ok && data.next) { location.replace(data.next + location.hash); return; }
    button.disabled = false;
    say(data.detail || NO_ANSWER);
    input.select();
  });

  fetch("/api/health").then((r) => r.json()).then((d) => sourceLine(d.source_url)).catch(() => {});
})();
