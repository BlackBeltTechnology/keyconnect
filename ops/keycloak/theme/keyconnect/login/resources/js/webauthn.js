// WebAuthn sign-in button: the inputs base Keycloak passes in an inline script come from data-* attributes here.
import { authenticateByWebAuthn } from "./webauthnAuthenticate.js";

const btn = document.getElementById("authenticateWebAuthnButton");
btn?.addEventListener("click", () => {
  const d = btn.dataset;
  authenticateByWebAuthn({
    isUserIdentified: d.userIdentified === "true",
    challenge: d.challenge,
    userVerification: d.userVerification,
    rpId: d.rpId,
    createTimeout: Number(d.createTimeout),
    errmsg: d.errmsg,
  });
}, { once: true });
