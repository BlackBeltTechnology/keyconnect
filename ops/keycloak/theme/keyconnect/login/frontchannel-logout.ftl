<#-- Front-channel logout: each client's logout URL loads in a hidden frame; login.js continues to the redirect once
     the page (and the frames) loaded (base theme does this with an inline script). -->
<#import "template.ftl" as layout>
<@layout.registrationLayout showUser=false; section>
  <#if section = "header">${msg("frontchannel-logout.title")}
  <#elseif section = "subtitle"><p class="muted">${msg("frontchannel-logout.message")}</p>
  <#elseif section = "form">
    <div class="stack">
      <ul class="list kc-choices">
        <#list logout.clients as c>
        <li><span class="icon-badge"><@layout.icon "logout"/></span><span>${c.name}</span><iframe src="${c.frontChannelLogoutUrl}" title="${c.name}" hidden></iframe></li>
        </#list>
      </ul>
      <#if logout.logoutRedirectUri?has_content>
      <a class="btn btn-primary lg-submit" id="continue" href="${logout.logoutRedirectUri}" data-logout-redirect><span>${msg("doContinue")}</span><@layout.icon "arrow-right"/></a>
      </#if>
    </div>
  </#if>
</@layout.registrationLayout>
