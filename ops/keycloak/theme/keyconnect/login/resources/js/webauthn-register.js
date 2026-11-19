// Register-a-security-key button: the inputs base Keycloak passes in an inline script come from data-* attributes here.
import { registerByWebAuthn } from "./webauthnRegister.js";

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
    initLabel: d.initLabel,
    initLabelPrompt: d.initLabelPrompt,
    errmsg: d.errmsg,
  });
}, { once: true });
