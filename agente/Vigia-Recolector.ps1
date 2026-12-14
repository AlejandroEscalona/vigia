<#
.SYNOPSIS
    Recolector de Vigía: recoge datos de Directorio Activo, servidores, copias y certificados y los envía a Vigía.

.DESCRIPTION
    Solo LECTURA: no modifica nada en el dominio ni en los servidores.
    Pensado para ejecutarse cada hora (Programador de tareas) en un servidor del dominio con el módulo
    ActiveDirectory (RSAT-AD-PowerShell), con una cuenta de servicio (idealmente gMSA).
    Compatible con Windows PowerShell 5.1 y PowerShell 7.

.EXAMPLE
    # Prueba sin enviar nada (muestra el JSON):
    .\Vigia-Recolector.ps1 -VigiaUrl https://vigia.aytolazubia.local:8088 -DryRun

.EXAMPLE
    # Envío real con el token guardado en un fichero protegido:
    .\Vigia-Recolector.ps1 -VigiaUrl https://vigia.aytolazubia.local:8088 -TokenFile C:\Vigia\token.txt `
        -VeeamServer VEEAM01 -WsbServers FS01 -BackupFolders @{ Name = 'Copias NAS'; Path = '\\NAS01\copias'; Pattern = '*.vbk' }
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$VigiaUrl,
    [string]$Token,
    [string]$TokenFile,
    [string]$CheckId = 'recolector',
    # Servidores a revisar. Si se omite: todos los equipos habilitados de AD con «Server» en el sistema operativo.
    [string[]]$Servers,
    # Servicios que deben estar en ejecución (solo se comprueban si existen y están en inicio automático).
    [string[]]$CriticalServices = @('NTDS', 'DNS', 'Netlogon', 'LanmanServer', 'Spooler', 'W32Time'),
    # Builds de Windows sin soporte (revisar periódicamente con Microsoft Lifecycle).
    [string[]]$UnsupportedClientBuilds = @('19041', '19042', '19043', '19044', '19045', '22000', '22621', '22631', '26100'),
    [string[]]$UnsupportedServerBuilds = @('7601', '9200', '9600', '14393'),
    [int]$InactiveDays = 90,
    [int]$CertDays = 60,
    # Fuentes de copias de seguridad (todas opcionales).
    [string]$VeeamServer,
    [string[]]$WsbServers = @(),
    [hashtable[]]$BackupFolders = @(),
    [switch]$SkipAD,
    [switch]$SkipServers,
    [switch]$SkipCerts,
    [switch]$DryRun,
    [string]$LogFile
)

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$now = Get-Date

function Write-Log([string]$Message) {
    $line = "{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $Message
    Write-Verbose $line
    if ($LogFile) { Add-Content -Path $LogFile -Value $line -Encoding UTF8 }
}

function ConvertTo-UserItem($u) {
    [ordered]@{
        sam        = [string]$u.SamAccountName
        name       = [string]$u.Name
        last_logon = if ($u.LastLogonDate) { $u.LastLogonDate.ToString('yyyy-MM-dd') } else { '' }
    }
}

# ── Directorio Activo ──────────────────────────────────────────────
function Get-ADData {
    Import-Module ActiveDirectory -ErrorAction Stop
    $limit = $now.AddDays(-$InactiveDays)
    $users = @(Get-ADUser -Filter 'Enabled -eq $true' -Properties LastLogonDate, PasswordNeverExpires, whenCreated)
    # Ojo: en PowerShell -and y -or tienen la misma precedencia → paréntesis obligatorios.
    $inactive = @($users | Where-Object { ($_.LastLogonDate -and $_.LastLogonDate -lt $limit) -or ((-not $_.LastLogonDate) -and $_.whenCreated -lt $limit) })
    $never = @($users | Where-Object { $_.PasswordNeverExpires })
    $locked = @(Search-ADAccount -LockedOut -UsersOnly)
    $domain = Get-ADDomain
    # Grupo «Admins. del dominio» por SID (RID 512): funciona con AD en cualquier idioma.
    $daGroup = Get-ADGroup -Identity "$($domain.DomainSID.Value)-512"
    $admins = @(Get-ADGroupMember -Identity $daGroup -Recursive | Where-Object { $_.objectClass -eq 'user' })
    $krbtgt = Get-ADUser -Identity krbtgt -Properties PasswordLastSet
    $computers = @(Get-ADComputer -Filter 'Enabled -eq $true' -Properties OperatingSystem, OperatingSystemVersion)
    $unsupported = @(foreach ($c in $computers) {
            $build = ''
            if ($c.OperatingSystemVersion -match '\((\d+)\)') { $build = $Matches[1] }
            $isServer = [bool]($c.OperatingSystem -like '*Server*')
            if (($isServer -and $UnsupportedServerBuilds -contains $build) -or ((-not $isServer) -and $UnsupportedClientBuilds -contains $build)) {
                [ordered]@{ name = $c.Name; os = [string]$c.OperatingSystem; version = [string]$c.OperatingSystemVersion; server = $isServer }
            }
        })
    [ordered]@{
        users_enabled         = $users.Count
        inactive_90           = @($inactive | ForEach-Object { ConvertTo-UserItem $_ })
        locked                = @($locked | ForEach-Object { ConvertTo-UserItem $_ })
        domain_admins         = @($admins | ForEach-Object { ConvertTo-UserItem $_ })
        pwd_never_expires     = @($never | ForEach-Object { ConvertTo-UserItem $_ })
        computers_unsupported = $unsupported
        computers_total       = $computers.Count
        krbtgt_pwd_age_days   = [int]($now - $krbtgt.PasswordLastSet).TotalDays
    }
}

# ── Servidores: accesibilidad, discos, parches, servicios ─────────
function Get-ServerData([string[]]$Names) {
    foreach ($name in $Names) {
        $item = [ordered]@{ name = $name; reachable = $false; last_patch_days = $null; uptime_days = $null; disks = @(); services_stopped = @() }
        $ping = Test-Connection -ComputerName $name -Count 1 -Quiet -ErrorAction SilentlyContinue
        try {
            $os = Get-CimInstance -ComputerName $name -ClassName Win32_OperatingSystem -OperationTimeoutSec 30 -ErrorAction Stop
            $item.reachable = $true
            $item.uptime_days = [int]($now - $os.LastBootUpTime).TotalDays
            $item.disks = @(Get-CimInstance -ComputerName $name -ClassName Win32_LogicalDisk -Filter 'DriveType=3' -ErrorAction Stop | ForEach-Object {
                    [ordered]@{ drive = $_.DeviceID; free_pct = [math]::Round($_.FreeSpace * 100 / [math]::Max([double]$_.Size, 1), 1); free_gb = [math]::Round($_.FreeSpace / 1GB, 1) }
                })
            try {
                $hf = Get-HotFix -ComputerName $name -ErrorAction Stop | Where-Object { $_.InstalledOn } | Sort-Object InstalledOn -Descending | Select-Object -First 1
                if ($hf) { $item.last_patch_days = [int]($now - [datetime]$hf.InstalledOn).TotalDays }
            } catch { Write-Log "No se pudieron leer los parches de ${name}: $($_.Exception.Message)" }
            foreach ($svc in $CriticalServices) {
                $s = Get-CimInstance -ComputerName $name -ClassName Win32_Service -Filter "Name='$svc'" -ErrorAction SilentlyContinue
                if ($s -and $s.StartMode -eq 'Auto' -and $s.State -ne 'Running') { $item.services_stopped += $svc }
            }
        } catch {
            # Si responde a ping pero no a CIM/WMI, es un problema de permisos o firewall, no una caída.
            $item.reachable = [bool]$ping
            $item.error = $_.Exception.Message
        }
        $item
    }
}

# ── Copias de seguridad ────────────────────────────────────────────
function Get-BackupData {
    $out = @()
    foreach ($name in $WsbServers) {
        try {
            # Copias de seguridad de Windows Server: 4 = correcta; el resto de IDs = errores (revisar con tu versión).
            $ids = 4, 5, 8, 9, 17, 22, 49, 50, 517, 521, 527, 528, 544, 545, 546, 561, 564, 612
            $ev = Get-WinEvent -ComputerName $name -FilterHashtable @{ LogName = 'Microsoft-Windows-Backup'; Id = $ids } -MaxEvents 1 -ErrorAction Stop
            $out += [ordered]@{
                name      = "Windows Server Backup · $name"
                result    = if ($ev.Id -eq 4) { 'Success' } else { 'Failed' }
                age_hours = [math]::Round(($now - $ev.TimeCreated).TotalHours, 1)
                detail    = if ($ev.Id -ne 4) { ($ev.Message -split "`n")[0] } else { '' }
            }
        } catch {
            $out += [ordered]@{ name = "Windows Server Backup · $name"; result = 'Unknown'; detail = $_.Exception.Message }
        }
    }
    if ($VeeamServer) {
        try {
            # Veeam Backup & Replication registra el evento 190 al terminar cada trabajo.
            $evs = Get-WinEvent -ComputerName $VeeamServer -FilterHashtable @{ LogName = 'Veeam Backup'; Id = 190; StartTime = $now.AddDays(-7) } -ErrorAction Stop
            $jobs = @{}
            foreach ($ev in $evs) {  # vienen ordenados del más reciente al más antiguo
                if ($ev.Message -match "'(.+?)'.*?\b(Success|Warning|Failed)\b") {
                    if (-not $jobs.ContainsKey($Matches[1])) { $jobs[$Matches[1]] = @{ result = $Matches[2]; time = $ev.TimeCreated } }
                }
            }
            foreach ($j in $jobs.Keys) {
                $out += [ordered]@{ name = "Veeam · $j"; result = $jobs[$j].result; age_hours = [math]::Round(($now - $jobs[$j].time).TotalHours, 1) }
            }
            if ($jobs.Count -eq 0) { $out += [ordered]@{ name = 'Veeam'; result = 'Failed'; detail = 'Ningún trabajo finalizado en los últimos 7 días' } }
        } catch {
            $out += [ordered]@{ name = 'Veeam'; result = 'Unknown'; detail = $_.Exception.Message }
        }
    }
    foreach ($bf in $BackupFolders) {
        $pattern = if ($bf.Pattern) { $bf.Pattern } else { '*' }
        try {
            $latest = Get-ChildItem -Path $bf.Path -Filter $pattern -File -Recurse:([bool]$bf.Recurse) -ErrorAction Stop |
                Sort-Object LastWriteTime -Descending | Select-Object -First 1
            if ($latest) {
                $out += [ordered]@{
                    name      = $bf.Name
                    result    = 'Success'
                    age_hours = [math]::Round(($now - $latest.LastWriteTime).TotalHours, 1)
                    detail    = "$($latest.Name) · $([math]::Round($latest.Length / 1MB)) MB"
                }
            } else {
                $out += [ordered]@{ name = $bf.Name; result = 'Failed'; detail = "No hay ficheros $pattern en $($bf.Path)" }
            }
        } catch {
            $out += [ordered]@{ name = $bf.Name; result = 'Unknown'; detail = $_.Exception.Message }
        }
    }
    $out
}

# ── Certificados de los servidores (requiere WinRM) ────────────────
function Get-CertData([string[]]$Names) {
    $res = Invoke-Command -ComputerName $Names -ErrorAction SilentlyContinue -ArgumentList $CertDays -ScriptBlock {
        param($days)
        # Por cada sujeto se toma el certificado más reciente (así no avisan los ya renovados).
        Get-ChildItem Cert:\LocalMachine\My | Where-Object { $_.HasPrivateKey } | Group-Object Subject |
            ForEach-Object { $_.Group | Sort-Object NotAfter -Descending | Select-Object -First 1 } |
            Where-Object { $_.NotAfter -lt (Get-Date).AddDays($days) } |
            ForEach-Object { [pscustomobject]@{ subject = $_.Subject; days = [int]($_.NotAfter - (Get-Date)).TotalDays } }
    }
    @($res | ForEach-Object { [ordered]@{ server = $_.PSComputerName; subject = $_.subject; days = $_.days } })
}

# ── Programa principal ─────────────────────────────────────────────
if (-not $Token -and $TokenFile) { $Token = (Get-Content -Path $TokenFile -Raw).Trim() }
if (-not $Token -and -not $DryRun) { throw 'Indica -Token o -TokenFile (o usa -DryRun para probar).' }

$report = [ordered]@{ version = 1; host = $env:COMPUTERNAME; generated = $now.ToString('s'); errors = @() }

if (-not $SkipAD) {
    try { $report.ad = Get-ADData; Write-Log 'Directorio Activo leído' }
    catch { $report.errors += "Directorio Activo: $($_.Exception.Message)" }
}
if (-not $Servers -and -not $SkipServers) {
    try { $Servers = @(Get-ADComputer -Filter 'Enabled -eq $true -and OperatingSystem -like "*Server*"' | Select-Object -ExpandProperty Name) }
    catch { $report.errors += "Lista de servidores: $($_.Exception.Message)" }
}
if (-not $SkipServers -and $Servers) {
    $report.servers = @(Get-ServerData -Names $Servers)
    foreach ($s in $report.servers) { if ($s.error) { $report.errors += "$($s.name): $($s.error)" } }
}
if ($VeeamServer -or $WsbServers.Count -or $BackupFolders.Count) {
    $report.backups = @(Get-BackupData)
}
if (-not $SkipCerts -and $Servers) {
    try { $report.certs = Get-CertData -Names $Servers }
    catch { $report.errors += "Certificados: $($_.Exception.Message)" }
}

$json = $report | ConvertTo-Json -Depth 8
if ($DryRun) {
    $json
    return
}
$uri = "$($VigiaUrl.TrimEnd('/'))/api/agent/$CheckId"
$body = [Text.Encoding]::UTF8.GetBytes($json)
$resp = Invoke-RestMethod -Uri $uri -Method Post -Headers @{ Authorization = "Bearer $Token" } -Body $body `
    -ContentType 'application/json; charset=utf-8' -TimeoutSec 60
Write-Log "Informe enviado a $uri ($($resp.evaluated) controles evaluados, $($report.errors.Count) errores)"
Write-Output "Informe enviado: $($resp | ConvertTo-Json -Compress)"

