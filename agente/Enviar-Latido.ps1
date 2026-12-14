<#
.SYNOPSIS
    Envía un «latido» a Vigía al terminar una tarea (copia de seguridad, script, sincronización…).

.DESCRIPTION
    Úsalo al final de cualquier tarea programada. Si Vigía no recibe el latido a tiempo, o lo recibe con -Status fail, avisa.
    Ejemplos de uso:
      - Veeam: Trabajo → Almacenamiento → Avanzado → Scripts → «Ejecutar el siguiente script después del trabajo».
      - Windows Server Backup / robocopy / scripts propios: llamarlo al final del script.

.EXAMPLE
    .\Enviar-Latido.ps1 -Url https://vigia.aytolazubia.local:8088/api/push/TOKEN -Status ok -Message 'Copia NAS correcta'

.EXAMPLE
    # Copia con robocopy + latido (robocopy devuelve < 8 cuando no hay errores):
    robocopy D:\Datos \\NAS01\copias\datos /MIR /R:2 /W:5 /LOG:C:\Vigia\robocopy.log
    $estado = if ($LASTEXITCODE -lt 8) { 'ok' } else { 'fail' }
    .\Enviar-Latido.ps1 -Url $url -Status $estado -Message "robocopy código $LASTEXITCODE"
#>
param(
    [Parameter(Mandatory = $true)][string]$Url,
    [ValidateSet('ok', 'fail')][string]$Status = 'ok',
    [string]$Message = ''
)
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$query = "status=$Status&msg=$([uri]::EscapeDataString($Message))"
$sep = if ($Url.Contains('?')) { '&' } else { '?' }
try {
    Invoke-RestMethod -Uri "$Url$sep$query" -Method Get -TimeoutSec 20 | Out-Null
    Write-Output "Latido enviado ($Status)."
} catch {
    # Si Vigía no está accesible, la ausencia del latido hará saltar el aviso igualmente.
    Write-Warning "No se pudo enviar el latido a Vigía: $($_.Exception.Message)"
}

