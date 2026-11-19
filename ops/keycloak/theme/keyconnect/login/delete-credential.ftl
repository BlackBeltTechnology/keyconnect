<#-- Remove a credential (app-initiated action delete_credential). -->
<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=false showUser=false; section>
  <#if section = "header">${msg("deleteCredentialTitle", credentialLabel)}
  <#elseif section = "subtitle"><p class="muted" id="kc-delete-text">${msg("deleteCredentialMessage", credentialLabel)}</p>
  <#elseif section = "form">
    <form class="stack" action="${url.loginAction}" method="post">
      <button type="submit" class="btn btn-danger lg-submit" id="kc-accept" name="accept" value="accept"><@layout.icon "trash"/><span>${msg("doConfirmDelete")}</span></button>
      <button type="submit" class="btn btn-ghost lg-submit" id="kc-decline" name="cancel-aia" value="true">${msg("doCancel")}</button>
    </form>
  </#if>
</@layout.registrationLayout>
