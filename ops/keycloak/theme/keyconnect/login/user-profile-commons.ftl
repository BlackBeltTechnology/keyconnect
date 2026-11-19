<#-- User profile fields (update profile, and any page Keycloak renders through userProfileFormFields) with the
     KeyConnect field, input, select and textarea components. Covers Keycloak's input types: text and html5-*,
     textarea, select/multiselect, select-radiobuttons/multiselect-checkboxes (options from the `options` validator). -->
<#import "template.ftl" as layout>
<#macro userProfileFormFields>
  <#list profile.attributes as attribute>
    <#if attribute.name == 'locale' && realm.internationalizationEnabled && locale.currentLanguageTag?has_content>
      <input type="hidden" id="${attribute.name}" name="${attribute.name}" value="${locale.currentLanguageTag}">
    <#else>
      <#nested "beforeField" attribute>
      <#assign bad = messagesPerField.existsError(attribute.name)>
      <#assign kind = attribute.annotations.inputType!''>
      <#assign options = (attribute.validators.options.options)![]>
      <div class="field">
        <#if kind == 'select-radiobuttons' || kind == 'multiselect-checkboxes'>
        <fieldset class="kc-radio-list"><legend class="label">${advancedMsg(attribute.displayName!'')}<#if attribute.required> <span class="faint" aria-hidden="true">*</span></#if></legend>
          <#list options as option>
          <label class="row lg-check"><input type="${(kind == 'select-radiobuttons')?then('radio', 'checkbox')}" id="${attribute.name}-${option}" name="${attribute.name}" value="${option}"<#if attribute.values?seq_contains(option)> checked</#if><#if attribute.readOnly> disabled</#if>> ${advancedMsg(option)}</label>
          </#list>
        </fieldset>
        <#else>
        <label for="${attribute.name}">${advancedMsg(attribute.displayName!'')}<#if attribute.required> <span class="faint" aria-hidden="true">*</span></#if></label>
        <#if attribute.annotations.inputHelperTextBefore??><span class="hint" id="form-help-text-before-${attribute.name}">${kcSanitize(advancedMsg(attribute.annotations.inputHelperTextBefore))?no_esc}</span></#if>
        <#if kind == 'textarea'>
        <textarea class="textarea" id="${attribute.name}" name="${attribute.name}"<#if attribute.readOnly> disabled</#if><#if bad> aria-invalid="true" aria-describedby="${attribute.name}-err"</#if>>${(attribute.value!'')}</textarea>
        <#elseif kind == 'select' || kind == 'multiselect'>
        <select class="select" id="${attribute.name}" name="${attribute.name}"<#if kind == 'multiselect'> multiple</#if><#if attribute.readOnly> disabled</#if><#if bad> aria-invalid="true" aria-describedby="${attribute.name}-err"</#if>>
          <#if kind == 'select'><option value=""></option></#if>
          <#list options as option><option value="${option}"<#if attribute.values?seq_contains(option)> selected</#if>>${advancedMsg(option)}</option></#list>
        </select>
        <#else>
        <input class="input" type="${kind?starts_with('html5-')?then(kind[6..], 'text')}" id="${attribute.name}" name="${attribute.name}" value="${(attribute.value!'')}" dir="ltr"
               <#if attribute.autocomplete??>autocomplete="${attribute.autocomplete}"</#if><#if attribute.annotations.inputTypePlaceholder??> placeholder="${advancedMsg(attribute.annotations.inputTypePlaceholder)}"</#if><#if attribute.annotations.inputTypePattern??> pattern="${attribute.annotations.inputTypePattern}"</#if><#if attribute.annotations.inputTypeMaxlength??> maxlength="${attribute.annotations.inputTypeMaxlength}"</#if><#if attribute.readOnly> disabled</#if><#if bad> aria-invalid="true" aria-describedby="${attribute.name}-err"</#if>>
        </#if>
        </#if>
        <@layout.fieldError attribute.name attribute.name/>
        <#if attribute.annotations.inputHelperTextAfter??><span class="hint" id="form-help-text-after-${attribute.name}">${kcSanitize(advancedMsg(attribute.annotations.inputHelperTextAfter))?no_esc}</span></#if>
      </div>
      <#nested "afterField" attribute>
    </#if>
  </#list>
</#macro>
