<#-- KeyConnect login layout (mockups/web #/keycloak): brand panel beside the sign-in card. No inline script or
     style: theme-boot.js sets data-theme before paint, login.js does the rest (CSP-ready, design C6). -->
<#macro icon name extra="">
<svg class="icon ${extra}" aria-hidden="true"><use href="${url.resourcesPath}/vendor/icons.svg#i-${name}"/></svg></#macro>

<#macro alert type text>
<#assign kind = ({"error": "danger", "warning": "warn", "success": "ok", "info": "info"}[type])!"info">
<#assign glyph = ({"error": "alert-circle", "warning": "alert-triangle", "success": "circle-check", "info": "info-circle"}[type])!"info-circle">
<div class="alert alert-${kind}" role="alert"><@icon glyph/><div>${kcSanitize(text)?no_esc}</div></div></#macro>

<#macro registrationLayout bodyClass="" displayInfo=false displayMessage=true displayRequiredFields=false showUser=true anotherWayInline=false>
<!DOCTYPE html>
<html lang="${lang}" data-theme="dark">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="robots" content="noindex, nofollow">
    <title>${msg("keyconnectTitle")}</title>
    <script src="${url.resourcesPath}/js/theme-boot.js"></script>
    <link rel="stylesheet" href="${url.resourcesPath}/styles/tokens.css">
    <link rel="stylesheet" href="${url.resourcesPath}/styles/base.css">
    <link rel="stylesheet" href="${url.resourcesPath}/styles/components.css">
    <link rel="stylesheet" href="${url.resourcesPath}/styles/keyconnect.css">
    <script type="module" src="${url.resourcesPath}/js/login.js"></script>
</head>
<body class="${bodyClass}" data-page-id="login-${pageId}" data-sprite="${url.resourcesPath}/vendor/icons.svg"
      data-sso-poll-url="${url.ssoLoginInOtherTabsUrl}"<#if authenticationSession??> data-auth-session-hash="${authenticationSession.authSessionIdHash}"</#if>>
<div class="lg">
  <section class="lg-brand" aria-labelledby="lg-h">
    <svg class="lg-bg lg-bg-fade-left" viewBox="0 0 800 680" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
      <g transform="translate(524 40)"><g class="kc-bar"><rect class="q-owner" width="20" height="10" rx="5"/><rect class="q-grant" x="24" width="140" height="10" rx="5"/><rect class="q-public" x="169" width="46" height="10" rx="5"/></g></g>
      <g transform="translate(370 84)"><g class="kc-bar"><rect class="q-owner" width="106" height="10" rx="5"/><rect class="q-grant" x="110" width="120" height="10" rx="5"/><rect class="q-public" x="234" width="88" height="10" rx="5"/></g></g>
      <g transform="translate(316 128)"><g class="kc-bar"><rect class="q-owner" width="232" height="10" rx="5"/><rect class="q-grant" x="236" width="59" height="10" rx="5"/><rect class="q-public" x="299" width="54" height="10" rx="5"/></g></g>
      <g transform="translate(260 172)"><g class="kc-bar"><rect class="q-owner" width="198" height="10" rx="5"/><rect class="q-grant" x="202" width="86" height="10" rx="5"/><rect class="q-public" x="292" width="103" height="10" rx="5"/></g></g>
      <g transform="translate(229 216)"><g class="kc-bar"><rect class="q-owner" width="260" height="10" rx="5"/><rect class="q-grant" x="264" width="113" height="10" rx="5"/><rect class="q-public" x="381" width="78" height="10" rx="5"/></g></g>
      <g transform="translate(431 260)"><g class="kc-bar"><rect class="q-owner" width="117" height="10" rx="5"/><rect class="q-grant" x="121" width="70" height="10" rx="5"/><rect class="q-public" x="195" width="95" height="10" rx="5"/></g></g>
      <g transform="translate(381 304)"><g class="kc-bar"><rect class="q-owner" width="131" height="10" rx="5"/><rect class="q-grant" x="135" width="65" height="10" rx="5"/><rect class="q-public" x="205" width="104" height="10" rx="5"/></g></g>
      <g transform="translate(520 348)"><g class="kc-bar"><rect class="q-owner" width="35" height="10" rx="5"/><rect class="q-grant" x="39" width="63" height="10" rx="5"/><rect class="q-public" x="106" width="70" height="10" rx="5"/></g></g>
      <g transform="translate(366 392)"><g class="kc-bar"><rect class="q-owner" width="256" height="10" rx="5"/><rect class="q-grant" x="260" width="37" height="10" rx="5"/><rect class="q-public" x="301" width="53" height="10" rx="5"/></g></g>
      <g transform="translate(460 436)"><g class="kc-bar"><rect class="q-owner" width="154" height="10" rx="5"/><rect class="q-grant" x="158" width="50" height="10" rx="5"/><rect class="q-public" x="212" width="57" height="10" rx="5"/></g></g>
      <g transform="translate(452 480)"><g class="kc-bar"><rect class="q-owner" width="106" height="10" rx="5"/><rect class="q-grant" x="110" width="94" height="10" rx="5"/><rect class="q-public" x="208" width="75" height="10" rx="5"/></g></g>
      <g transform="translate(260 524)"><g class="kc-bar"><rect class="q-owner" width="244" height="10" rx="5"/><rect class="q-grant" x="248" width="106" height="10" rx="5"/><rect class="q-public" x="359" width="77" height="10" rx="5"/></g></g>
      <g transform="translate(299 568)"><g class="kc-bar"><rect class="q-owner" width="264" height="10" rx="5"/><rect class="q-grant" x="268" width="78" height="10" rx="5"/><rect class="q-public" x="350" width="84" height="10" rx="5"/></g></g>
      <g transform="translate(363 612)"><g class="kc-bar"><rect class="q-owner" width="106" height="10" rx="5"/><rect class="q-grant" x="110" width="77" height="10" rx="5"/><rect class="q-public" x="191" width="92" height="10" rx="5"/></g></g>
    </svg>
    <span class="brand"><span class="brand-mark"><@icon "key" "icon-sm"/></span>KeyConnect</span>
    <div class="lg-copy">
      <h1 id="lg-h">${msg("keyconnectTagline")}</h1>
      <p>${msg("keyconnectPitch")}</p>
    </div>
    <figure class="lg-shot" aria-hidden="true"><img class="only-dark" src="${url.resourcesPath}/assets/app-dark.png" width="400" height="680" alt=""><img class="only-light" src="${url.resourcesPath}/assets/app-light.png" width="400" height="680" alt=""></figure>
  </section>
  <main id="main" class="lg-form">
    <div class="lg-tools"><button type="button" class="btn btn-ghost btn-icon" id="kc-theme" hidden><@icon "device-desktop"/></button></div>
    <div class="lg-card stack-lg">
      <div class="stack lg-head">
        <h2 id="kc-page-title"><#nested "header"></h2>
        <#nested "subtitle">
        <#if showUser && auth?has_content && auth.showUsername() && !auth.showResetCredentials()>
          <p class="lg-user" id="kc-username"><span id="kc-attempted-username">${auth.attemptedUsername}</span>
            <a class="lg-a" id="reset-login" href="${url.loginRestartFlowUrl}">${msg("keyconnectOtherAccount")}</a></p>
        </#if>
      </div>
      <#-- App-initiated actions should not see warnings about the action they are completing. -->
      <#if displayMessage && message?has_content && (message.type != 'warning' || !isAppInitiatedAction??)>
        <@alert message.type message.summary/>
      </#if>
      <#nested "form">
      <#if auth?has_content && auth.showTryAnotherWayLink()>
        <form id="kc-select-try-another-way-form" action="${url.loginAction}" method="post"><input type="hidden" name="tryAnotherWay" value="on"></form>
        <#if !anotherWayInline>
          <button type="submit" form="kc-select-try-another-way-form" class="lp-linkbtn lg-a lg-small" id="try-another-way">${msg("doTryAnotherWay")}</button>
        </#if>
      </#if>
      <#if switchOrganizationEnabled?? && switchOrganizationEnabled>
        <form id="kc-switch-organization-form" action="${url.loginAction}" method="post"><input type="hidden" name="switchOrganization" value="true">
          <button type="submit" class="lp-linkbtn lg-a lg-small" id="switch-organization">${msg("doSwitchOrganization")}</button></form>
      </#if>
      <#nested "socialProviders">
      <#if displayInfo><#nested "info"></#if>
    </div>
    <p class="lg-foot faint">${msg("keyconnectFooter")}</p>
  </main>
</div>
</body>
</html>
</#macro>
