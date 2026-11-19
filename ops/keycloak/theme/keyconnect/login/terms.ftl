<#-- Terms and conditions (required action TERMS_AND_CONDITIONS, when an admin enables it). -->
<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=false showUser=false; section>
  <#if section = "header">${msg("termsTitle")}
  <#elseif section = "form">
    <div class="stack-lg">
      <div class="kc-terms muted" id="kc-terms-text">${kcSanitize(msg("termsText"))?no_esc}</div>
      <form class="stack" action="${url.loginAction}" method="post">
        <@layout.submit label=msg("doAccept") id="kc-accept" name="accept" value="accept"/>
        <button type="submit" class="btn btn-ghost lg-submit" id="kc-decline" name="cancel" value="cancel">${msg("doDecline")}</button>
      </form>
    </div>
  </#if>
</@layout.registrationLayout>
