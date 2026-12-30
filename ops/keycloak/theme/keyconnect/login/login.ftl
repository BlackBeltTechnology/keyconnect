<#-- Sign in (mockups/web #/keycloak): Email, Password with show toggle, Forgot password?, Keep me signed in
     (Keycloak remember-me), "Use a passkey" (Keycloak passkeys: autofill in the email field and the passkey dialog,
     js/passkeys.js), one button per configured identity provider. One inline alert for every error;
     after a failed attempt focus goes to the password field. Keycloak's form ids stay (#username, #password, #kc-login). -->
<#import "template.ftl" as layout>
<#assign failed = messagesPerField.existsError('username','password')>
<@layout.registrationLayout displayMessage=!failed displayInfo=true; section>
  <#if section = "header">${msg("loginAccountTitle")}
  <#elseif section = "subtitle"><p class="muted">${msg("keyconnectSignInHint")}</p>
  <#elseif section = "form">
    <#if realm.password>
    <form id="kc-form-login" class="stack-lg" action="${url.loginAction}" method="post" novalidate
          data-validate="password" data-msg-missing="${msg("keyconnectMissingCredentials")}">
      <div id="kc-error" class="alert alert-danger" role="alert"<#if !failed> hidden</#if>><@layout.icon "alert-circle"/><div><#if failed>${kcSanitize(messagesPerField.getFirstError('username','password'))?no_esc}</#if></div></div>
      <div class="stack">
        <#if !usernameHidden??>
        <div class="field"><label for="username">${msg("email")}</label>
          <input class="input" id="username" name="username" type="email" value="${(login.username!'')}" placeholder="you@company.com"
                 autocomplete="${(enableWebAuthnConditionalUI?has_content)?then('username webauthn', 'username')}" dir="ltr" required<#if !failed> autofocus</#if><#if failed> aria-invalid="true"</#if>></div>
        </#if>
        <div class="field"><div class="row-between"><label for="password">${msg("password")}</label>
          <#if realm.resetPasswordAllowed><a class="lg-a lg-xs" href="${url.loginResetCredentialsUrl}">${msg("doForgotPassword")}</a></#if></div>
          <div class="input-affix-end"><input class="input" id="password" name="password" type="password" autocomplete="current-password" dir="ltr" required<#if failed || usernameHidden??> autofocus</#if><#if failed> aria-invalid="true"</#if>>
            <button type="button" class="btn btn-ghost btn-sm btn-icon" data-password-toggle aria-controls="password" aria-pressed="false"
                    aria-label="${msg("showPassword")}" data-label-show="${msg("showPassword")}" data-label-hide="${msg("hidePassword")}"><@layout.icon "eye"/></button></div></div>
        <#if realm.rememberMe && !usernameHidden??>
        <label class="row lg-check"><input type="checkbox" id="rememberMe" name="rememberMe"<#if login.rememberMe??> checked</#if>> ${msg("rememberMe")}</label>
        </#if>
      </div>
      <input type="hidden" id="id-hidden-input" name="credentialId"<#if auth.selectedCredential?has_content> value="${auth.selectedCredential}"</#if>>
      <button type="submit" class="btn btn-primary lg-submit" id="kc-login" name="login" value="login"><@layout.icon "login"/><span>${msg("doLogIn")}</span></button>
    </form>
    <@passkey/>
    </#if>
  <#elseif section = "socialProviders">
    <#if realm.password && social?? && social.providers?has_content>
    <div class="lg-or" role="separator"><span>${msg("keyconnectOr")}</span></div>
    <div class="stack lg-idps" id="kc-social-providers">
      <#list social.providers as p>
      <a class="btn lg-wide" id="social-${p.alias}" href="${p.loginUrl}" data-once-link><@layout.icon (p.providerId == "github")?then("brand-github", "shield-lock")/><span>${msg("keyconnectContinueWith", p.displayName!p.alias)}</span></a>
      </#list>
    </div>
    </#if>
  <#elseif section = "info">
    <#if realm.password && realm.registrationAllowed && !registrationDisabled??>
    <p class="lg-note" id="kc-registration">${msg("keyconnectNoAccount")} <a class="lg-a" href="${url.registrationUrl}">${msg("keyconnectSignUp")}</a></p>
    </#if>
    <p class="lg-note"><@layout.icon "lock" "icon-sm"/><span>${msg("keyconnectSecuredBy")}</span></p>
  </#if>
</@layout.registrationLayout>

<#-- Keycloak passkeys (realm WebAuthn passwordless policy, passkeys on): the forms js/webauthnAuthenticate.js fills
     and submits, and the "Use a passkey" button carrying base Keycloak's inline-script inputs as data-*. -->
<#macro passkey>
  <#if enableWebAuthnConditionalUI?has_content>
    <form id="webauth" action="${url.loginAction}" method="post" hidden>
      <input type="hidden" id="clientDataJSON" name="clientDataJSON">
      <input type="hidden" id="authenticatorData" name="authenticatorData">
      <input type="hidden" id="signature" name="signature">
      <input type="hidden" id="credentialId" name="credentialId">
      <input type="hidden" id="userHandle" name="userHandle">
      <input type="hidden" id="error" name="error">
    </form>
    <#if authenticators??>
    <form id="authn_select" hidden><#list authenticators.authenticators as a><input type="hidden" name="authn_use_chk" value="${a.credentialId}"></#list></form>
    </#if>
    <div class="lg-or" role="separator"><span>${msg("keyconnectOr")}</span></div>
    <button type="button" class="btn lg-wide" id="authenticateWebAuthnButton"
            data-user-identified="${isUserIdentified}" data-challenge="${challenge}" data-user-verification="${userVerification}"
            data-rp-id="${rpId}" data-create-timeout="${createTimeout?c}" data-mediation="${mediation!'conditional'}"
            data-attachment="${authenticatorAttachment!''}" data-errmsg="${msg("webauthn-unsupported-browser-text")}"
            data-errmsg-passkey="${msg("passkey-unsupported-browser-text")}"><@layout.icon "key"/><span>${msg("keyconnectUsePasskey")}</span></button>
    <script type="module" src="${url.resourcesPath}/js/passkeys.js"></script>
  </#if>
</#macro>
