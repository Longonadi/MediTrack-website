/* MediTrack shared behaviour: nav drawer, message dismiss, submit loading state, blur validation. */
(function () {
  "use strict";

  // Navigation drawer (below 1024px)
  const shell = document.querySelector("[data-shell]");
  const toggle = document.querySelector("[data-nav-toggle]");
  if (shell && toggle) {
    const sidebar = document.getElementById("sidebar");
    const setOpen = (open) => {
      shell.classList.toggle("nav-open", open);
      toggle.setAttribute("aria-expanded", String(open));
      toggle.querySelector(".visually-hidden").textContent = open ? "Close menu" : "Open menu";
      if (open) { const first = sidebar.querySelector("a"); if (first) first.focus(); }
    };
    toggle.addEventListener("click", () => setOpen(!shell.classList.contains("nav-open")));
    document.querySelectorAll("[data-nav-close]").forEach((el) => el.addEventListener("click", () => setOpen(false)));
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && shell.classList.contains("nav-open")) { setOpen(false); toggle.focus(); }
    });
  }

  // Dismissable messages
  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-dismiss]");
    if (btn) btn.closest(".msg").remove();
  });

  // Submit buttons: show progress, keep width, block double submission.
  document.addEventListener("submit", (e) => {
    const form = e.target;
    if (form.dataset.submitting === "1") { e.preventDefault(); return; }
    const btn = e.submitter || form.querySelector("button[type=submit]");
    if (!btn || !btn.dataset.loading) return;
    form.dataset.submitting = "1";
    btn.style.minWidth = btn.offsetWidth + "px";
    btn.setAttribute("aria-busy", "true");
    // Keep the clicked button's name/value in the submission.
    if (btn.name) {
      const hidden = document.createElement("input");
      hidden.type = "hidden"; hidden.name = btn.name; hidden.value = btn.value;
      form.appendChild(hidden);
    }
    const label = btn.querySelector("[data-label]") || btn;
    label.textContent = btn.dataset.loading;
    window.setTimeout(() => { btn.disabled = true; }, 0);
  });

  // Validate on blur, next to the field, using the browser's constraint checks.
  document.addEventListener("focusout", (e) => {
    const input = e.target;
    if (!input.matches || !input.matches(".field input, .field select, .field textarea")) return;
    if (input.closest("form[novalidate-blur]")) return;
    const field = input.closest(".field");
    let msg = field.querySelector(".field-error[data-client]");
    if (input.value === "" && !input.required) { if (msg) msg.remove(); input.removeAttribute("aria-invalid"); return; }
    if (input.checkValidity()) {
      if (msg) msg.remove();
      if (!field.querySelector(".field-error:not([data-client])")) input.removeAttribute("aria-invalid");
      return;
    }
    if (!msg) {
      msg = document.createElement("span");
      msg.className = "field-error"; msg.dataset.client = "1";
      msg.id = (input.id || input.name) + "-client-error";
      input.insertAdjacentElement("afterend", msg);
      const ids = (input.getAttribute("aria-describedby") || "").split(" ").filter(Boolean);
      if (!ids.includes(msg.id)) { ids.push(msg.id); input.setAttribute("aria-describedby", ids.join(" ")); }
    }
    msg.textContent = input.validationMessage;
    input.setAttribute("aria-invalid", "true");
  });

  // Print buttons
  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-print]")) window.print();
  });

  // Confirmation for destructive actions
  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-confirm]");
    if (el && !window.confirm(el.dataset.confirm)) e.preventDefault();
  });
})();
