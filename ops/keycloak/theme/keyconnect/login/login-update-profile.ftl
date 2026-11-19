<#-- Update profile (required actions UPDATE_PROFILE and VERIFY_PROFILE). -->
<#import "template.ftl" as layout>
<#import "user-profile-commons.ftl" as userProfileCommons>
<@layout.registrationLayout displayMessage=messagesPerField.exists('global') showUser=false; section>
  <#if section = "header">${msg("loginProfileTitle")}
  <#elseif section = "subtitle"><p class="muted">${msg("keyconnectProfileHint")}</p>
  <#elseif section = "form">
    <form id="kc-update-profile-form" class="stack-lg" action="${url.loginAction}" method="post">
      <div class="stack"><@userProfileCommons.userProfileFormFields/></div>
      <@layout.submit label=msg("doSubmit") id="kc-update-profile"/>
      <@layout.cancelAction/>
    </form>
  </#if>
</@layout.registrationLayout>
