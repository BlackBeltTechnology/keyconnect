<#-- Update password (required action UPDATE_PASSWORD, e.g. after a temporary password, and the reset link). -->
<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=!messagesPerField.existsError('password','password-confirm'); section>
  <#if section = "header">${msg("updatePasswordTitle")}
  <#elseif section = "subtitle"><p class="muted">${msg("keyconnectUpdatePasswordHint")}</p>
  <#elseif section = "form">
    <form id="kc-passwd-update-form" class="stack-lg" action="${url.loginAction}" method="post" novalidate>
      <div class="stack">
        <@layout.passwordField id="password-new" label=msg("passwordNew") autocomplete="new-password" autofocus=true error="password" hint=msg("keyconnectNewPasswordRules")/>
        <@layout.passwordField id="password-confirm" label=msg("passwordConfirm") autocomplete="new-password"/>
        <@layout.logoutOtherSessions/>
      </div>
      <@layout.submit label=msg("keyconnectSavePassword") id="kc-update-password" name="login" value="login"/>
      <@layout.cancelAction/>
    </form>
  </#if>
</@layout.registrationLayout>
