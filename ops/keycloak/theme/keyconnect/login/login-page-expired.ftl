<#-- Page expired (back button or a stale tab): start over, or continue where Keycloak is. -->
<#import "template.ftl" as layout>
<@layout.registrationLayout showUser=false; section>
  <#if section = "header">${msg("pageExpiredTitle")}
  <#elseif section = "subtitle"><p class="muted">${msg("keyconnectPageExpiredHint")}</p>
  <#elseif section = "form">
    <div class="stack" id="instruction1">
      <a class="btn btn-primary lg-submit" id="loginContinueLink" href="${url.loginAction}"><span>${msg("keyconnectContinueSignIn")}</span><@layout.icon "arrow-right"/></a>
      <a class="btn lg-wide" id="loginRestartLink" href="${url.loginRestartFlowUrl}"><@layout.icon "rotate"/><span>${msg("keyconnectStartOver")}</span></a>
    </div>
  </#if>
</@layout.registrationLayout>
