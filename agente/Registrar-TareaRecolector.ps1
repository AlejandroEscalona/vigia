<#
.SYNOPSIS
    Registra la tarea programada que ejecuta el recolector de Vigía cada hora.

.DESCRIPTION
    Recomendado: cuenta de servicio administrada de grupo (gMSA). Crearla una vez en un controlador de dominio:
        New-ADServiceAccount -Name gmsa-vigia -DNSHostName gmsa-vigia.aytolazubia.local `
            -PrincipalsAllowedToRetrieveManagedPassword "SERVIDOR-RECOLECTOR$"
        # En el servidor del recolector:
        Install-ADServiceAccount gmsa-vigia ; Test-ADServiceAccount gmsa-vigia
    Permisos mínimos de la cuenta: lectura de AD (por defecto), consulta remota de WMI/CIM y del registro de eventos
    en los servidores (grupos locales «Usuarios de administración remota», «Lectores del registro de eventos» y permiso
    en el espacio de nombres WMI root\cimv2), y lectura de las carpetas de copias si se usan.

.EXAMPLE
    .\Registrar-TareaRecolector.ps1 -VigiaUrl https://vigia.aytolazubia.local:8088 -Account 'AYTOLAZUBIA\gmsa-vigia$' `
        -ExtraArgs "-VeeamServer VEEAM01 -WsbServers FS01"
#>
param(
    [Parameter(Mandatory = $true)][string]$VigiaUrl,
    [string]$ScriptPath = 'C:\Vigia\Vigia-Recolector.ps1',
    [string]$TokenFile = 'C:\Vigia\token.txt',
    [string]$Account = 'AYTOLAZUBIA\gmsa-vigia$',
    [int]$EveryMinutes = 60,
    [string]$ExtraArgs = ''
)

$arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`" -VigiaUrl $VigiaUrl -TokenFile `"$TokenFile`" -LogFile C:\Vigia\recolector.log $ExtraArgs"
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory (Split-Path $ScriptPath)
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes(5) -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes)
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -StartWhenAvailable -MultipleInstances IgnoreNew

if ($Account.EndsWith('$')) {
    # gMSA: Windows gestiona la contraseña (LogonType Password + cuenta acabada en $).
    $principal = New-ScheduledTaskPrincipal -UserId $Account -LogonType Password -RunLevel Limited
    Register-ScheduledTask -TaskName 'Vigia - Recolector' -Action $action -Trigger $trigger -Principal $principal `
        -Settings $settings -Description 'Envía a Vigía el estado del Directorio Activo, servidores, copias y certificados.' -Force
} else {
    # Cuenta de servicio normal: se pide la contraseña (necesaria para acceder a otros servidores por red).
    $cred = Get-Credential -UserName $Account -Message 'Contraseña de la cuenta de servicio del recolector'
    Register-ScheduledTask -TaskName 'Vigia - Recolector' -Action $action -Trigger $trigger -Settings $settings `
        -User $cred.UserName -Password $cred.GetNetworkCredential().Password -RunLevel Limited `
        -Description 'Envía a Vigía el estado del Directorio Activo, servidores, copias y certificados.' -Force
}
Write-Output "Tarea registrada. Pruébala ahora con: Start-ScheduledTask -TaskName 'Vigia - Recolector' ; luego revisa C:\Vigia\recolector.log y el panel de Vigía."

