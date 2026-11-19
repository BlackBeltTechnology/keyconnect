<#-- Forgot password: the email (or username) Keycloak sends the reset link to. -->
<#import "template.ftl" as layout>
<@layout.registrationLayout displayInfo=true displayMessage=!messagesPerField.existsError('username'); section>
  <#if section = "header">${msg("emailForgotTitle")}
  <#elseif section = "subtitle"><p class="muted"><#if realm.duplicateEmailsAllowed>${msg("emailInstructionUsername")}<#else>${msg("emailInstruction")}</#if></p>
  <#elseif section = "form">
    <form id="kc-reset-password-form" class="stack-lg" action="${url.loginAction}" method="post" novalidate>
      <@layout.textField id="username" label=realm.loginWithEmailAllowed?then(msg("email"), msg("username")) value=(auth.attemptedUsername!'')
          type=realm.loginWithEmailAllowed?then("email", "text") autocomplete="username" autofocus=true required=true/>
      <@layout.submit label=msg("keyconnectSendResetLink") glyph="arrow-right"/>
    </form>
  <#elseif section = "info"><@layout.backToLogin/>
  </#if>
</@layout.registrationLayout>
