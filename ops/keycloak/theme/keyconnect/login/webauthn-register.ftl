<#-- Register a security key (required action webauthn-register). Keycloak's inline script lives in
     js/webauthn-register.js (inputs as data-* on the button); the hidden ids are what js/webauthnRegister.js fills. -->
<#import "template.ftl" as layout>
<@layout.registrationLayout showUser=false; section>
  <#if section = "header">${msg("webauthn-registration-title")}
  <#elseif section = "subtitle"><p class="muted">${msg("keyconnectWebauthnRegisterHint")}</p>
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
        <@layout.logoutOtherSessions/>
      </form>
      <button type="button" class="btn btn-primary lg-submit" id="registerWebAuthn"
              data-challenge="${challenge}" data-userid="${userid}" data-username="${username}"
              data-signature-algorithms="<#list signatureAlgorithms as a>${a?c}<#sep>,</#list>" data-rp-entity-name="${rpEntityName}"
              data-rp-id="${rpId}" data-attestation="${attestationConveyancePreference}" data-attachment="${authenticatorAttachment}"
              data-require-resident-key="${requireResidentKey}" data-resident-key="${residentKey}"
              data-user-verification="${userVerificationRequirement}" data-create-timeout="${createTimeout?c}"
              data-exclude-credential-ids="${excludeCredentialIds}" data-init-label="${msg("webauthn-registration-init-label")}"
              data-init-label-prompt="${msg("webauthn-registration-init-label-prompt")}" data-errmsg="${msg("webauthn-unsupported-browser-text")}"><@layout.icon "key"/><span>${msg("doRegisterSecurityKey")}</span></button>
      <#if !isSetRetry?has_content && isAppInitiatedAction?has_content>
      <form id="kc-webauthn-settings-form" action="${url.loginAction}" method="post">
        <button type="submit" class="btn btn-ghost lg-submit" id="cancelWebAuthnAIA" name="cancel-aia" value="true">${msg("doCancel")}</button>
      </form>
      </#if>
    </div>
    <script type="module" src="${url.resourcesPath}/js/webauthn-register.js"></script>
  </#if>
</@layout.registrationLayout>
