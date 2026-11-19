<#-- Keycloak info page (signed out, account updated, email sent, action link to continue). -->
<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=false showUser=false; section>
  <#if section = "header"><#if messageHeader??>${kcSanitize(msg("${messageHeader}"))?no_esc}<#else>${message.summary}</#if>
  <#elseif section = "form">
    <div class="stack" id="kc-info-message">
      <p class="muted instruction">${message.summary}<#if requiredActions??><#list requiredActions>: <strong><#items as reqActionItem>${kcSanitize(msg("requiredAction.${reqActionItem}"))?no_esc}<#sep>, </#items></strong></#list></#if></p>
      <#if !skipLink??>
        <#if pageRedirectUri?has_content><@layout.backToApplication pageRedirectUri/>
        <#elseif actionUri?has_content><a class="btn btn-primary lg-submit" id="kc-proceed" href="${actionUri}"><span>${msg("proceedWithAction")}</span><@layout.icon "arrow-right"/></a>
        <#elseif (client.baseUrl)?has_content><@layout.backToApplication client.baseUrl/>
        </#if>
      </#if>
    </div>
  </#if>
</@layout.registrationLayout>
