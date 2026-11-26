/**
 * Homepage hero lead form (2026-11-25). Submits to /api/marketing/leads
 * instead of a mailto: link, so a visitor's email is actually captured and
 * the site owner gets notified, rather than relying on the visitor's own
 * mail client being configured. Degrades to the button staying a plain
 * disabled "Sending..." state and an inline error on failure -- it never
 * throws the visitor to a blank page.
 */
(function () {
  "use strict";

  function ready(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  ready(function () {
    var form = document.querySelector(".lead-form");
    if (!form) return;

    var emailInput = form.querySelector(".lead-input");
    var hpInput = form.querySelector(".lead-hp");
    var submitBtn = form.querySelector(".lead-submit");
    var statusEl = document.createElement("p");
    statusEl.className = "lead-status";
    statusEl.setAttribute("aria-live", "polite");
    form.insertAdjacentElement("afterend", statusEl);

    function setStatus(text, isError) {
      statusEl.textContent = text;
      statusEl.classList.toggle("lead-status-error", !!isError);
      statusEl.classList.toggle("lead-status-ok", !isError && !!text);
    }

    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      if (!emailInput || !emailInput.value || !emailInput.checkValidity()) {
        if (emailInput) emailInput.reportValidity();
        return;
      }
      var email = emailInput.value.trim();
      submitBtn.disabled = true;
      var originalLabel = submitBtn.textContent;
      submitBtn.textContent = "Sending...";
      setStatus("", false);

      fetch("/api/marketing/leads", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          work_email: email,
          source_page: "homepage-hero",
          hp: hpInput ? hpInput.value : ""
        })
      }).then(function (res) {
        if (!res.ok) throw new Error("request failed");
        return res.json();
      }).then(function () {
        setStatus("Thanks — we'll be in touch shortly.", false);
        emailInput.value = "";
        submitBtn.textContent = originalLabel;
        submitBtn.disabled = false;
      }).catch(function () {
        setStatus("Something went wrong — please email us at oracle.ai@infobeans.com instead.", true);
        submitBtn.textContent = originalLabel;
        submitBtn.disabled = false;
      });
    });
  });
})();
