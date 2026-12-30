<#-- Sign up (registration is on; no confirmation mail). Profile fields through
     user-profile-commons, then the password and its confirmation; Keycloak's form ids stay (#kc-register-form,
     #password, #password-confirm). A new account grants nothing until an admin adds the person or they accept an
     invite. -->
<#import "template.ftl" as layout>
<#import "user-profile-commons.ftl" as userProfileCommons>
<@layout.registrationLayout displayMessage=messagesPerField.exists('global'); section>
  <#if section = "header">${msg("registerTitle")}
  <#elseif section = "subtitle"><p class="muted">${msg("keyconnectRegisterHint")}</p>
  <#elseif section = "form">
    <form id="kc-register-form" class="stack-lg" action="${url.registrationAction}" method="post" novalidate>
      <div class="stack">
        <@userProfileCommons.userProfileFormFields; callback, attribute></@userProfileCommons.userProfileFormFields>
        <@layout.passwordField id="password" label=msg("password") autocomplete="new-password" error="password" hint=msg("keyconnectPasswordRules")/>
        <@layout.passwordField id="password-confirm" label=msg("passwordConfirm") autocomplete="new-password"/>
      </div>
      <@layout.submit label=msg("doRegister") id="kc-register" name="register" value="register"/>
      <@layout.backToLogin/>
    </form>
  </#if>
</@layout.registrationLayout>
