// Register-a-security-key button: the inputs base Keycloak passes in an inline script come from data-* attributes here.
import { registerByWebAuthn } from "./webauthnRegister.js";

const named = (list, ua) => list.find(([re]) => re.test(ua))?.[1];
/** "Chrome on macOS, 30 Dec 2026, 14:05": Keycloak refuses a second passkey with the same name, so the time is in it. */
function autoLabel(ua = navigator.userAgent) {
  const browser = named([[/Edg/, "Edge"], [/OPR\//, "Opera"], [/Firefox|FxiOS/, "Firefox"], [/Chrome|CriOS/, "Chrome"], [/Safari/, "Safari"]], ua) || "Browser";
  const system = named([[/iPhone/, "iPhone"], [/iPad/, "iPad"], [/Android/, "Android"], [/Windows/, "Windows"], [/CrOS/, "ChromeOS"], [/Mac OS X/, "macOS"], [/Linux/, "Linux"]], ua);
  const at = new Date().toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  return `${browser}${system ? ` on ${system}` : ""}, ${at}`;
}

const btn = document.getElementById("registerWebAuthn");
btn?.addEventListener("click", () => {
  const d = btn.dataset;
  registerByWebAuthn({
    challenge: d.challenge,
    userid: d.userid,
    username: d.username,
    signatureAlgorithms: d.signatureAlgorithms ? d.signatureAlgorithms.split(",").map(Number) : [],
    rpEntityName: d.rpEntityName,
    rpId: d.rpId,
    attestationConveyancePreference: d.attestation,
    authenticatorAttachment: d.attachment,
    requireResidentKey: d.requireResidentKey,
    residentKey: d.residentKey,
    userVerificationRequirement: d.userVerification,
    createTimeout: Number(d.createTimeout),
    excludeCredentialIds: d.excludeCredentialIds,
    initLabel: "autoLabel" in d ? autoLabel() : d.initLabel,
    initLabelPrompt: d.initLabelPrompt,
    errmsg: d.errmsg,
  });
}, { once: true });
