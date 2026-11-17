<#-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<#-- SCR-SHELL-01, "First run": the first platform administrator, created with the setup code. -->
<#import "template.ftl" as layout>
<#import "field.ftl" as field>
<#import "buttons.ftl" as buttons>
<@layout.registrationLayout displayMessage=true; section>
    <#if section = "header">
        ${msg("datalabFirstAdministratorTitle")}
    <#elseif section = "form">
        <p id="datalab-first-administrator-intro">${msg("datalabFirstAdministratorIntro")}</p>
        <form id="datalab-first-administrator" class="${properties.kcFormClass!}" action="${url.loginAction}" method="post" novalidate="novalidate">
            <@field.input name="setupCode" label=msg("datalabSetupCode") autocomplete="one-time-code" autofocus=true required=true />
            <@field.input name="email" label=msg("email") value=(email!'') autocomplete="email" required=true />
            <@field.input name="firstName" label=msg("firstName") autocomplete="given-name" required=true />
            <@field.input name="lastName" label=msg("lastName") autocomplete="family-name" required=true />
            <@field.password name="password" label=msg("password") autocomplete="new-password" required=true />
            <@field.password name="password-confirm" label=msg("passwordConfirm") autocomplete="new-password" required=true />
            <@buttons.actionGroup>
                <@buttons.button id="datalab-create-administrator" name="create" label="datalabCreateAdministrator" />
            </@buttons.actionGroup>
        </form>
    </#if>
</@layout.registrationLayout>
