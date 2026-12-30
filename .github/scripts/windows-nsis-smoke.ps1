# NSIS installer smoke (release-deployment "Installers per platform"): silent per-user install, Add/Remove Programs
# entry branded "KeyConnect" with this version, the installed app passes the startup smoke (`--smoke`), silent
# uninstall removes files and entry. The installer runs from Downloads under the website's name
# (`…@kc.example.com.exe`): the installed app finds that server on first start, and none with the plain release name
# there instead; keyconnect:// opens the installed app. With -Previous: the previous release's Setup.exe is installed first and this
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

# First start: the app says which server the installer's name carried. Nothing is clicked, so nothing is contacted.
function Suggests([string] $exe, [string] $want) {
  $out = Join-Path $env:TEMP "kc-suggests.log"
  $prefix = "server address from the installer's name: "
  $p = Start-Process $exe -PassThru -RedirectStandardOutput $out
  $line = $null
  for ($i = 0; $i -lt 90 -and -not $line; $i++) {
    Start-Sleep 1
    $line = Select-String -Path $out -Pattern "^$prefix" | Select-Object -First 1 -ExpandProperty Line
    if ($p.HasExited) { break }
  }
  if (-not $p.HasExited) { $p.Kill($true); $p.WaitForExit() }
  Get-Content $out
  if ($line -ne "$prefix$want") { throw "first start: expected '$prefix$want', got '$line'" }
  Write-Host "installer name check: OK ($want)"
}

if ($Previous) {
  $null = Install $Previous $PreviousVersion
  Write-Host "previous release $PreviousVersion installed; upgrading"
}
$downloads = Join-Path $env:USERPROFILE "Downloads"
$null = New-Item -ItemType Directory -Force $downloads
$named = Join-Path $downloads "$([IO.Path]::GetFileNameWithoutExtension($Setup))@kc.example.com.exe"
Copy-Item $Setup $named
$app = Install $named $Version
$scheme = (Get-Item "HKCU:\Software\Classes\keyconnect\shell\open\command").GetValue("")
if ($scheme -ne "`"$app`" `"%1`"") { throw "keyconnect:// runs '$scheme', not the installed app $app" }
Write-Host "keyconnect:// -> $scheme"
Smoke $app
Suggests $app "kc.example.com"
Remove-Item $named
$plain = Join-Path $downloads (Split-Path $Setup -Leaf)
Copy-Item $Setup $plain
Suggests $app "none"
Remove-Item $plain

$e = (Entries)[0]
$un = if ($e.QuietUninstallString) { $e.QuietUninstallString } else { "$($e.UninstallString) /S" }
Write-Host "uninstalling: $un"
Start-Process cmd.exe -ArgumentList "/c", $un -Wait
for ($i = 0; $i -lt 60 -and ((Test-Path $app) -or (Entries).Count -gt 0); $i++) { Start-Sleep 1 }  # NSIS re-spawns from %TEMP%
if (Test-Path $app) { throw "uninstall left $app" }
if ((Entries).Count -gt 0) { throw "uninstall left the Add/Remove Programs entry" }
Write-Host "NSIS smoke: OK"
