<#-- Security key sign-in. Keycloak's inline script lives in js/webauthn.js (inputs as data-* on the button); the
     hidden form ids are the ones js/webauthnAuthenticate.js fills and submits. -->
<#import "template.ftl" as layout>
<@layout.registrationLayout showUser=true; section>
  <#if section = "header">${msg("webauthn-login-title")}
  <#elseif section = "subtitle"><p class="muted">${msg("keyconnectWebauthnHint")}</p>
  <#elseif section = "form">
    <div class="stack-lg" id="kc-form-webauthn">
      <form id="webauth" action="${url.loginAction}" method="post">
        <input type="hidden" id="clientDataJSON" name="clientDataJSON">
        <input type="hidden" id="authenticatorData" name="authenticatorData">
        <input type="hidden" id="signature" name="signature">
        <input type="hidden" id="credentialId" name="credentialId">
        <input type="hidden" id="userHandle" name="userHandle">
        <input type="hidden" id="error" name="error">
      </form>
      <#if authenticators??>
      <form id="authn_select"><#list authenticators.authenticators as a><input type="hidden" name="authn_use_chk" value="${a.credentialId}"></#list></form>
      <#if shouldDisplayAuthenticators?? && shouldDisplayAuthenticators>
      <ul class="list kc-choices" aria-label="${msg("webauthn-available-authenticators")}">
        <#list authenticators.authenticators as a>
        <li id="kc-webauthn-authenticator-item-${a?index}"><span class="icon-badge"><@layout.icon "key"/></span>
          <span class="stack kc-choice-body"><strong id="kc-webauthn-authenticator-label-${a?index}">${a.label}</strong>
            <#if a.transports?? && a.transports.displayNameProperties?has_content><span class="muted lg-small" id="kc-webauthn-authenticator-transport-${a?index}"><#list a.transports.displayNameProperties as p>${msg(p)}<#sep>, </#list></span></#if>
            <span class="faint lg-xs"><span id="kc-webauthn-authenticator-createdlabel-${a?index}">${msg('webauthn-createdAt-label')}</span> <span id="kc-webauthn-authenticator-created-${a?index}">${a.createdAt}</span></span></span></li>
        </#list>
      </ul>
      </#if>
      </#if>
      <button type="button" class="btn btn-primary lg-submit" id="authenticateWebAuthnButton" autofocus
              data-user-identified="${isUserIdentified}" data-challenge="${challenge}" data-user-verification="${userVerification}"
              data-rp-id="${rpId}" data-create-timeout="${createTimeout?c}" data-errmsg="${msg("webauthn-unsupported-browser-text")}"><@layout.icon "key"/><span>${msg("webauthn-doAuthenticate")}</span></button>
    </div>
    <script type="module" src="${url.resourcesPath}/js/webauthn.js"></script>
  </#if>
</@layout.registrationLayout>
