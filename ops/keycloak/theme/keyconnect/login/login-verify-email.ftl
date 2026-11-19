<#-- Verify email (required action VERIFY_EMAIL): Keycloak sent a link; resend or, app-initiated, cancel. -->
<#import "template.ftl" as layout>
<@layout.registrationLayout displayInfo=true showUser=false; section>
  <#if section = "header">${msg("emailVerifyTitle")}
  <#elseif section = "subtitle"><p class="muted instruction"><#if verifyEmail??>${msg("emailVerifyInstruction1", verifyEmail)}<#else>${msg("emailVerifyInstruction4", user.email)}</#if></p>
  <#elseif section = "form">
    <#if isAppInitiatedAction??>
    <form id="kc-verify-email-form" class="stack" action="${url.loginAction}" method="post">
      <@layout.submit label=verifyEmail???then(msg("emailVerifyResend"), msg("emailVerifySend")) id="kc-send"/>
      <@layout.cancelAction/>
    </form>
    </#if>
  <#elseif section = "info">
    <#if !isAppInitiatedAction??>
    <p class="lg-small muted">${msg("emailVerifyInstruction2")} <a class="lg-a" id="kc-resend" href="${url.loginAction}">${msg("keyconnectResendEmail")}</a></p>
    </#if>
  </#if>
</@layout.registrationLayout>
