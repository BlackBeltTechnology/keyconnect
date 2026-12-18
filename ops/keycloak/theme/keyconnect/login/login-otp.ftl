<#-- Second step (mockups/web #/keycloak, OTP step): "Verification code", 6 digits (spaces allowed, login.js strips them).
     A malformed code never reaches Keycloak (login.js shows "Enter the 6-digit code."); Keycloak's own errors land in
     the same field message. "Use a passkey" is Keycloak's try-another-way (passkey or security key). -->
<#import "template.ftl" as layout>
<#assign failed = messagesPerField.existsError('totp')>
<@layout.registrationLayout displayMessage=!failed showUser=false anotherWayInline=true; section>
  <#if section = "header">${msg("keyconnectOtpTitle")}
  <#elseif section = "subtitle"><p class="muted">${msg("keyconnectOtpHint", auth.attemptedUsername!"")}</p>
  <#elseif section = "form">
    <form id="kc-otp-login-form" class="stack-lg" action="${url.loginAction}" method="post" novalidate
          data-validate="otp" data-msg-invalid="${msg("keyconnectOtpInvalid")}">
      <#if otpLogin.userOtpCredentials?size gt 1>
      <fieldset class="kc-radio-list"><legend class="label">${msg("keyconnectOtpDevice")}</legend>
        <#list otpLogin.userOtpCredentials as c>
        <label class="row lg-check"><input type="radio" id="kc-otp-credential-${c?index}" name="selectedCredentialId" value="${c.id}"<#if c.id == otpLogin.selectedCredentialId> checked</#if>> ${c.userLabel}</label>
        </#list>
      </fieldset>
      </#if>
      <div class="field"><label for="otp">${msg("loginOtpOneTime")}</label>
        <input class="input mono" id="otp" name="otp" type="text" placeholder="123 456" inputmode="numeric" autocomplete="one-time-code" maxlength="7" dir="ltr" autofocus<#if failed> aria-invalid="true" aria-describedby="otp-err"</#if>>
        <span class="error-text" id="otp-err"<#if !failed> hidden</#if>><@layout.icon "alert-circle" "icon-sm"/><span><#if failed>${kcSanitize(messagesPerField.get('totp'))?no_esc}</#if></span></span></div>
      <button type="submit" class="btn btn-primary lg-submit" id="kc-login" name="login" value="login">${msg("keyconnectOtpSubmit")}</button>
      <div class="row-between lg-small">
        <a class="lg-a" id="reset-login" href="${url.loginRestartFlowUrl}">${msg("keyconnectOtherAccount")}</a>
        <#if auth?has_content && auth.showTryAnotherWayLink()><button type="submit" form="kc-select-try-another-way-form" class="lp-linkbtn lg-a" id="try-another-way">${msg("keyconnectUseSecurityKey")}</button></#if>
      </div>
    </form>
  </#if>
</@layout.registrationLayout>
