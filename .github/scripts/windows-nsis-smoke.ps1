# NSIS installer smoke (release-deployment "Installers per platform"): silent per-user install, Add/Remove Programs
# entry branded "KeyConnect" with this version, the installed app passes the startup smoke (`--smoke`), silent
# uninstall removes files and entry. With -Previous: the previous release's Setup.exe is installed first and this
# build upgrades it in place (one entry, new version). Usage:
#   windows-nsis-smoke.ps1 -Setup <KeyConnect-Setup-<v>-<arch>.exe> -Version <v> [-Previous <older Setup.exe> -PreviousVersion <pv>]
param(
  [Parameter(Mandatory)] [string] $Setup,
  [Parameter(Mandatory)] [string] $Version,
  [string] $Previous = "",
  [string] $PreviousVersion = ""
)
$ErrorActionPreference = "Stop"

function Entries {
  $roots = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall", "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall"
  @(Get-ChildItem $roots -ErrorAction SilentlyContinue | Get-ItemProperty | Where-Object { $_.DisplayName -eq "KeyConnect" })
}

function Install([string] $exe, [string] $want) {
  Write-Host "installing $exe (/S)"
  $p = Start-Process $exe -ArgumentList "/S" -Wait -PassThru
  if ($p.ExitCode -ne 0) { throw "installer exit $($p.ExitCode)" }
  $e = Entries
  if ($e.Count -ne 1) { throw "expected 1 Add/Remove Programs entry named KeyConnect, found $($e.Count)" }
  if ($e[0].DisplayVersion -ne $want) { throw "DisplayVersion '$($e[0].DisplayVersion)', expected '$want'" }
  $dir = $e[0].InstallLocation.Trim('"')
  $app = Get-ChildItem $dir -Filter *.exe | Where-Object { $_.Name -notlike "uninstall*" } | Select-Object -First 1
  if (-not $app) { throw "no app exe under $dir" }
  Write-Host "installed: $($app.FullName), DisplayVersion $($e[0].DisplayVersion), Publisher '$($e[0].Publisher)'"
  return $app.FullName
}

function Smoke([string] $exe) {
  $p = Start-Process $exe -ArgumentList "--smoke" -PassThru
  if (-not $p.WaitForExit(90000)) { $p.Kill(); throw "installed app: no exit within 90 s" }
  if ($p.ExitCode -ne 0) { throw "installed app --smoke exit $($p.ExitCode)" }
  Write-Host "installed app startup smoke: OK"
}

if ($Previous) {
  $null = Install $Previous $PreviousVersion
  Write-Host "previous release $PreviousVersion installed; upgrading"
}
$app = Install $Setup $Version
Smoke $app

$e = (Entries)[0]
$un = if ($e.QuietUninstallString) { $e.QuietUninstallString } else { "$($e.UninstallString) /S" }
Write-Host "uninstalling: $un"
Start-Process cmd.exe -ArgumentList "/c", $un -Wait
for ($i = 0; $i -lt 60 -and ((Test-Path $app) -or (Entries).Count -gt 0); $i++) { Start-Sleep 1 }  # NSIS re-spawns from %TEMP%
if (Test-Path $app) { throw "uninstall left $app" }
if ((Entries).Count -gt 0) { throw "uninstall left the Add/Remove Programs entry" }
Write-Host "NSIS smoke: OK"
