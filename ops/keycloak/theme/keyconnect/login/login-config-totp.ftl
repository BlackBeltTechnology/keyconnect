<#-- Set up two-step verification (required action CONFIGURE_TOTP): scan the QR code (or type the key), then confirm
     with one code. Device name is required once the user already has an authenticator. The entry name is the TOTP
     issuer, the realm display name "KeyConnect (<domain>)", so several installs sit side by side in one app. -->
<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=!messagesPerField.existsError('totp','userLabel'); section>
  <#if section = "header">${msg("loginTotpTitle")}
  <#elseif section = "subtitle"><p class="muted">${msg("keyconnectTotpHint")}</p>
  <#elseif section = "form">
    <ol class="stack kc-steps" id="kc-totp-settings">
      <li><span>${msg("loginTotpStep1")}</span>
        <span class="faint lg-small" id="kc-totp-supported-apps"><#list totp.supportedApplications as app>${msg(app)}<#sep>, </#list></span></li>
      <#if mode?? && mode = "manual">
      <li><span>${msg("loginTotpManualStep2")}</span>
        <code class="code kc-secret" id="kc-totp-secret-key">${totp.totpSecretEncoded}</code>
        <dl class="kv">
          <dt>${msg("keyconnectTotpEntry")}</dt><dd id="kc-totp-issuer">${realm.displayName!realm.name}</dd>
          <dt>${msg("loginTotpType")}</dt><dd id="kc-totp-type">${msg("loginTotp." + totp.policy.type)}</dd>
          <dt>${msg("loginTotpAlgorithm")}</dt><dd id="kc-totp-algorithm">${totp.policy.getAlgorithmKey()}</dd>
          <dt>${msg("loginTotpDigits")}</dt><dd id="kc-totp-digits">${totp.policy.digits}</dd>
          <#if totp.policy.type = "totp"><dt>${msg("loginTotpInterval")}</dt><dd id="kc-totp-period">${totp.policy.period}</dd>
          <#elseif totp.policy.type = "hotp"><dt>${msg("loginTotpCounter")}</dt><dd id="kc-totp-counter">${totp.policy.initialCounter}</dd></#if>
        </dl>
        <a class="lg-a lg-small" href="${totp.qrUrl}" id="mode-barcode">${msg("loginTotpScanBarcode")}</a></li>
      <#else>
      <li><span>${msg("loginTotpStep2")}</span>
        <img class="kc-qr" id="kc-totp-secret-qr-code" src="data:image/png;base64, ${totp.totpSecretQrCode}" width="160" height="160" alt="${msg("keyconnectTotpQrAlt")}">
        <a class="lg-a lg-small" href="${totp.manualUrl}" id="mode-manual">${msg("loginTotpUnableToScan")}</a></li>
      </#if>
      <li><span>${msg("loginTotpStep3")}</span></li>
    </ol>
    <form id="kc-totp-settings-form" class="stack-lg" action="${url.loginAction}" method="post">
      <div class="stack">
        <@layout.textField id="totp" label=msg("loginOtpOneTime") autocomplete="one-time-code" inputmode="numeric" required=true mono=true/>
        <@layout.textField id="userLabel" label=msg("loginTotpDeviceName") required=(totp.otpCredentials?size gte 1)/>
        <@layout.logoutOtherSessions/>
      </div>
      <input type="hidden" id="totpSecret" name="totpSecret" value="${totp.totpSecret}">
      <#if mode??><input type="hidden" id="mode" name="mode" value="${mode}"></#if>
      <@layout.submit label=msg("keyconnectTotpSubmit") id="saveTOTPBtn"/>
      <@layout.cancelAction id="cancelTOTPBtn"/>
    </form>
  </#if>
</@layout.registrationLayout>
