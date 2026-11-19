<#-- Out-of-band code page (redirect URI urn:ietf:wg:oauth:2.0:oob): the code to copy, or the error. -->
<#import "template.ftl" as layout>
<@layout.registrationLayout showUser=false; section>
  <#if section = "header"><#if code.success>${msg("codeSuccessTitle")}<#else>${kcSanitize(msg("codeErrorTitle", code.error))}</#if>
  <#elseif section = "form">
    <div class="stack" id="kc-code">
      <#if code.success>
      <p class="muted">${msg("copyCodeInstruction")}</p>
      <div class="field"><label for="code">${msg("keyconnectCode")}</label><input class="input mono" id="code" value="${code.code}" readonly></div>
      <#else>
      <@layout.alert "error" code.error/>
      </#if>
    </div>
  </#if>
</@layout.registrationLayout>
