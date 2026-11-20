// Passkey sign-in on the sign-in form (Keycloak passkeys, conditional UI): the inputs base Keycloak passes in an
// inline script come from data-* attributes on the "Use a passkey" button. On load the browser's autofill offers
// passkeys in the email field (mediation from the realm policy); the button opens the passkey dialog.
import { authenticateByWebAuthn } from "./webauthnAuthenticate.js";
import { initAuthenticate } from "./passkeysConditionalAuth.js";

const btn = document.getElementById("authenticateWebAuthnButton");
if (btn) {
  const d = btn.dataset;
  const args = {
    isUserIdentified: d.userIdentified === "true",
    challenge: d.challenge,
    userVerification: d.userVerification,
    rpId: d.rpId,
    createTimeout: Number(d.createTimeout),
    mediation: d.mediation || "conditional",
    authenticatorAttachment: d.attachment,
  };
  initAuthenticate({ errmsg: d.errmsgPasskey, ...args });
  btn.addEventListener("click", () => authenticateByWebAuthn({ errmsg: d.errmsg, ...args }), { once: true });
}
