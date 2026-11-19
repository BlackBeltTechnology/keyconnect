<#-- Sign out confirmation (logout without an id token hint). Submitting twice is prevented by login.js. -->
<#import "template.ftl" as layout>
<@layout.registrationLayout showUser=false; section>
  <#if section = "header">${msg("logoutConfirmTitle")}
  <#elseif section = "subtitle"><p class="muted">${msg("logoutConfirmHeader")}</p>
  <#elseif section = "form">
    <form id="kc-logout-confirm" class="stack" action="${url.logoutConfirmAction}" method="post">
      <input type="hidden" name="session_code" value="${logoutConfirm.code}">
      <@layout.submit label=msg("doLogout") id="kc-logout" name="confirmLogout" value="confirm" glyph="logout"/>
      <#if !logoutConfirm.skipLink && (client.baseUrl)?has_content><@layout.backToApplication client.baseUrl/></#if>
    </form>
  </#if>
</@layout.registrationLayout>
