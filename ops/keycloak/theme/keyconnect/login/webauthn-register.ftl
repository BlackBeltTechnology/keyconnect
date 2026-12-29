<#-- Register a security key (required action webauthn-register) or a passkey (webauthn-register-passwordless: the
     realm's passwordless policy requires a discoverable key, so residentKey "required" marks it; offered after a fresh
     web sign-in as an application-initiated action, "Not now" cancels it; no "Sign out from other devices", which means
     nothing to someone who just signed up, and js names it "<browser> on <system>, <date>"). Keycloak's inline script lives in
     js/webauthn-register.js (inputs as data-* on the button); the hidden ids are what js/webauthnRegister.js fills. -->
<#import "template.ftl" as layout>
<#assign passkey = (residentKey!'') == "required">
<@layout.registrationLayout showUser=false; section>
  <#if section = "header"><#if passkey>${msg("keyconnectPasskeyRegisterTitle")}<#else>${msg("webauthn-registration-title")}</#if>
  <#elseif section = "subtitle"><p class="muted"><#if passkey>${msg("keyconnectPasskeyRegisterHint")}<#else>${msg("keyconnectWebauthnRegisterHint")}</#if></p>
  <#elseif section = "form">
    <div class="stack-lg">
      <form id="register" class="stack" action="${url.loginAction}" method="post">
        <input type="hidden" id="clientDataJSON" name="clientDataJSON">
        <input type="hidden" id="attestationObject" name="attestationObject">
        <input type="hidden" id="publicKeyCredentialId" name="publicKeyCredentialId">
        <input type="hidden" id="authenticatorLabel" name="authenticatorLabel">
        <input type="hidden" id="transports" name="transports">
        <input type="hidden" id="authenticatorAttachment" name="authenticatorAttachment">
        <input type="hidden" id="error" name="error">
        <#if !passkey><@layout.logoutOtherSessions/></#if>
      </form>
      <button type="button" class="btn btn-primary lg-submit" id="registerWebAuthn"
              data-challenge="${challenge}" data-userid="${userid}" data-username="${username}"
              data-signature-algorithms="<#list signatureAlgorithms as a>${a?c}<#sep>,</#list>" data-rp-entity-name="${rpEntityName}"
              data-rp-id="${rpId}" data-attestation="${attestationConveyancePreference}" data-attachment="${authenticatorAttachment}"
              data-require-resident-key="${requireResidentKey}" data-resident-key="${residentKey}"
              data-user-verification="${userVerificationRequirement}" data-create-timeout="${createTimeout?c}"
              data-exclude-credential-ids="${excludeCredentialIds}" <#if passkey>data-auto-label<#else>data-init-label="${msg("webauthn-registration-init-label")}"
              data-init-label-prompt="${msg("webauthn-registration-init-label-prompt")}"</#if> data-errmsg="${msg("webauthn-unsupported-browser-text")}"><@layout.icon "key"/><span><#if passkey>${msg("keyconnectPasskeyRegister")}<#else>${msg("doRegisterSecurityKey")}</#if></span></button>
      <#if !isSetRetry?has_content && isAppInitiatedAction?has_content>
      <form id="kc-webauthn-settings-form" action="${url.loginAction}" method="post">
        <button type="submit" class="btn btn-ghost lg-submit" id="cancelWebAuthnAIA" name="cancel-aia" value="true"><#if passkey>${msg("keyconnectPasskeyNotNow")}<#else>${msg("doCancel")}</#if></button>
      </form>
      </#if>
    </div>
    <script type="module" src="${url.resourcesPath}/js/webauthn-register.js"></script>
  </#if>
</@layout.registrationLayout>
