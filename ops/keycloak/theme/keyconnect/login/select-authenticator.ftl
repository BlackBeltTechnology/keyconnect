<#-- Choose how to sign in (try another way): one card per alternative Keycloak offers. -->
<#import "template.ftl" as layout>
<#assign glyphs = {"kcAuthenticatorPasswordClass": "lock", "kcAuthenticatorOTPClass": "clock", "kcAuthenticatorWebAuthnClass": "key",
                   "kcAuthenticatorWebAuthnPasswordlessClass": "key", "kcAuthenticatorPasskeyClass": "key"}>
<@layout.registrationLayout showUser=true; section>
  <#if section = "header">${msg("loginChooseAuthenticator")}
  <#elseif section = "form">
    <form id="kc-select-credential-form" class="stack" action="${url.loginAction}" method="post">
      <#list auth.authenticationSelections as s>
      <button type="submit" class="btn kc-choice" name="authenticationExecution" value="${s.authExecId}" id="kc-select-${s?index}">
        <span class="icon-badge"><@layout.icon glyphs[s.iconCssClass]!"shield-lock"/></span>
        <span class="stack kc-choice-body"><strong>${msg('${s.displayName}')}</strong><span class="muted lg-small">${msg('${s.helpText}')}</span></span>
        <@layout.icon "chevron-right" "faint"/>
      </button>
      </#list>
    </form>
  </#if>
</@layout.registrationLayout>
