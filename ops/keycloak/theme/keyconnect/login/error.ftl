<#-- Keycloak error page (invalid link, unknown client, expired action...): the message and a way back. -->
<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=false showUser=false; section>
  <#if section = "header">${kcSanitize(msg("errorTitle"))?no_esc}
  <#elseif section = "form">
    <div class="stack" id="kc-error-message">
      <@layout.alert "error" message.summary/>
      <#if traceId??><p class="faint lg-small" id="traceId">${msg("traceIdSupportMessage", traceId)}</p></#if>
      <#if !skipLink?? && client?? && client.baseUrl?has_content><@layout.backToApplication client.baseUrl/></#if>
    </div>
  </#if>
</@layout.registrationLayout>
