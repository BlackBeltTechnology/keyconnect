<#-- Security key failed: "Try again" re-runs the WebAuthn step (base theme does this with an inline script; here the
     hidden inputs are filled server-side, so it is a plain form). -->
<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=true showUser=false; section>
  <#if section = "header">${kcSanitize(msg("webauthn-error-title"))?no_esc}
  <#elseif section = "form">
    <div class="stack">
      <form id="kc-error-credential-form" class="stack" action="${url.loginAction}" method="post">
        <input type="hidden" id="executionValue" name="authenticationExecution" value="${execution}">
        <input type="hidden" id="isSetRetry" name="isSetRetry" value="retry">
        <@layout.submit label=kcSanitize(msg("doTryAgain")) id="kc-try-again" name="try-again" value="try-again" glyph="rotate"/>
      </form>
      <#if isAppInitiatedAction??>
      <form id="kc-webauthn-settings-form" action="${url.loginAction}" method="post">
        <button type="submit" class="btn btn-ghost lg-submit" id="cancelWebAuthnAIA" name="cancel-aia" value="true">${msg("doCancel")}</button>
      </form>
      </#if>
    </div>
  </#if>
</@layout.registrationLayout>
