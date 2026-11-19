// KeyConnect login theme behaviour (module, external: the pages carry no inline script, design C6).
// Theme button (System -> Light -> Dark -> High contrast, shared `kc-theme-pref` with the web client),
// show-password toggle, client checks with the mockup's copy, submit-once, and Keycloak's session checks.
import { checkAuthSession, startSessionPolling } from "./authChecker.js";

const ORDER = ["system", "light", "dark", "contrast"];
const NAME = { system: "System", light: "Light", dark: "Dark", contrast: "High contrast" };
const ICON = { system: "device-desktop", light: "sun", dark: "moon", contrast: "palette" };
const mqLight = matchMedia("(prefers-color-scheme: light)");
const mqMore = matchMedia("(prefers-contrast: more)");
const systemTheme = () => (mqMore.matches ? "contrast" : mqLight.matches ? "light" : "dark");
const body = document.body.dataset;

let pref = localStorage.getItem("kc-theme-pref") || "system";
const themeBtn = document.getElementById("kc-theme");
function applyTheme() {
  document.documentElement.dataset.theme = pref === "system" ? systemTheme() : pref;
  if (!themeBtn) return;
  const next = ORDER[(ORDER.indexOf(pref) + 1) % ORDER.length];
  const now = pref === "system" ? `System (${NAME[systemTheme()].toLowerCase()})` : NAME[pref];
  const label = `Theme: ${now}. Switch to ${NAME[next].toLowerCase()}`;
  themeBtn.setAttribute("aria-label", label);
  themeBtn.title = label;
  themeBtn.querySelector("use").setAttribute("href", `${body.sprite}#i-${ICON[pref]}`);
}
themeBtn?.addEventListener("click", () => {
  pref = ORDER[(ORDER.indexOf(pref) + 1) % ORDER.length];
  localStorage.setItem("kc-theme-pref", pref);
  applyTheme();
});
[mqLight, mqMore].forEach((m) => m.addEventListener("change", () => pref === "system" && applyTheme()));
applyTheme();
if (themeBtn) themeBtn.hidden = false;

// Show password: one button per password field, label and icon follow the state.
document.querySelectorAll("[data-password-toggle]").forEach((btn) => {
  if (!btn.querySelector("use")) {
    // Keycloak's own pages (update password, register) render the button with an icon-font <i>: use our sprite
    btn.innerHTML = `<svg class="icon" aria-hidden="true"><use href="${body.sprite}#i-eye"/></svg>`;
    btn.setAttribute("aria-pressed", "false");
  }
  btn.addEventListener("click", () => {
    const input = document.getElementById(btn.getAttribute("aria-controls"));
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    btn.setAttribute("aria-pressed", String(show));
    btn.setAttribute("aria-label", show ? btn.dataset.labelHide : btn.dataset.labelShow);
    btn.querySelector("use").setAttribute("href", `${body.sprite}#i-${show ? "eye-off" : "eye"}`);
    input.focus();
  });
});

function showAlert(text) {
  const alert = document.getElementById("kc-error");
  alert.querySelector("div").textContent = text;
  alert.hidden = false;
}

function showFieldError(input, text) {
  const err = document.getElementById(`${input.id}-err`);
  err.querySelector("span").textContent = text;
  err.hidden = false;
  input.setAttribute("aria-invalid", "true");
  input.setAttribute("aria-describedby", err.id);
}

// Client checks run before Keycloak sees the form; malformed input never costs a brute-force attempt.
const checks = {
  password(form) {
    const user = form.querySelector("#username");
    const pw = form.querySelector("#password");
    if ((user && !user.value.trim()) || !pw.value) {
      showAlert(form.dataset.msgMissing);
      (user && !user.value.trim() ? user : pw).focus();
      return false;
    }
    return true;
  },
  otp(form) {
    const otp = form.querySelector("#otp");
    const code = otp.value.replace(/\s/g, "");
    if (!/^\d{6}$/.test(code)) {
      showFieldError(otp, form.dataset.msgInvalid);
      otp.focus();
      return false;
    }
    otp.value = code;
    return true;
  },
};

document.querySelectorAll("form").forEach((form) => {
  form.addEventListener("submit", (event) => {
    const check = checks[form.dataset.validate];
    if (check && !check(form)) {
      event.preventDefault();
      return;
    }
    if (form.dataset.submitted) {
      event.preventDefault();
      return;
    }
    form.dataset.submitted = "1";
  });
});

// Identity-provider links work once (Keycloak base behaviour, without its inline script).
document.addEventListener("click", (event) => {
  const link = event.target.closest("a[data-once-link]");
  if (!link) return;
  if (link.getAttribute("aria-disabled") === "true") {
    event.preventDefault();
    return;
  }
  link.setAttribute("aria-disabled", "true");
});

// Front-channel logout: continue to the redirect once the page and the clients' logout frames loaded (base
// Keycloak does this with an inline script).
const logoutNext = document.querySelector("a[data-logout-redirect]");
if (logoutNext) {
  const go = () => window.location.replace(logoutNext.href);
  if (document.readyState === "complete") go();
  else window.addEventListener("load", go, { once: true });
}

if (body.ssoPollUrl) startSessionPolling(body.ssoPollUrl);
if (body.authSessionHash) checkAuthSession(body.authSessionHash);
