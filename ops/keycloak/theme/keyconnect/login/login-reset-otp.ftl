<#-- Reset password flow, user with several authenticators: pick the one to remove. -->
<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=!messagesPerField.existsError('totp') showUser=false; section>
  <#if section = "header">${msg("keyconnectResetOtpTitle")}
  <#elseif section = "subtitle"><p class="muted" id="kc-otp-reset-form-description">${msg("otp-reset-description")}</p>
  <#elseif section = "form">
    <form id="kc-otp-reset-form" class="stack-lg" action="${url.loginAction}" method="post">
      <fieldset class="kc-radio-list"><legend class="sr-only">${msg("keyconnectOtpDevice")}</legend>
        <#list configuredOtpCredentials.userOtpCredentials as c>
        <label class="radio-card"><input type="radio" id="kc-otp-credential-${c?index}" name="selectedCredentialId" value="${c.id}"<#if c.id == configuredOtpCredentials.selectedCredentialId> checked</#if>>
          <span>${c.userLabel}</span></label>
        </#list>
      </fieldset>
      <@layout.submit label=msg("doSubmit") id="kc-otp-reset-form-submit"/>
    </form>
  </#if>
</@layout.registrationLayout>
