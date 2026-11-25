<#
.SYNOPSIS
  Deploys the lightbox code to the Raspberry Pi and restarts the service.

.EXAMPLE
  .\deploy.ps1                   # copy code, restart lightbox.service
  .\deploy.ps1 -NoRestart        # copy code only
  .\deploy.ps1 -InstallService   # also install systemd/lightbox.service and reload systemd

  Never touches /srv/lightbox/lightbox_config.py (the MQTT secrets live only on the Pi).
#>
param(
    [string]$PiHost = 'pi@10.85.125.40',
    [string]$RemoteDir = '/srv/lightbox',
    [switch]$NoRestart,
    [switch]$InstallService
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Invoke-Pi([string]$cmd) {
    ssh -o BatchMode=yes $PiHost $cmd
    if ($LASTEXITCODE -ne 0) { throw "Remote command failed ($LASTEXITCODE): $cmd" }
}

Write-Host "==> Copying code to ${PiHost}:$RemoteDir" -ForegroundColor Cyan
Invoke-Pi "mkdir -p $RemoteDir/tools"
scp -o BatchMode=yes lightbox.py lightbox_config.example.py "${PiHost}:$RemoteDir/"
if ($LASTEXITCODE -ne 0) { throw 'scp failed' }
scp -o BatchMode=yes tools/*.py "${PiHost}:$RemoteDir/tools/"
if ($LASTEXITCODE -ne 0) { throw 'scp of tools failed' }

if ($InstallService) {
    Write-Host '==> Installing systemd unit' -ForegroundColor Cyan
    scp -o BatchMode=yes systemd/lightbox.service "${PiHost}:/tmp/lightbox.service"
    if ($LASTEXITCODE -ne 0) { throw 'scp of service file failed' }
    Invoke-Pi 'sudo install -m 644 /tmp/lightbox.service /lib/systemd/system/lightbox.service && sudo systemctl daemon-reload && sudo systemctl enable lightbox'
}

if (-not $NoRestart) {
    Write-Host '==> Restarting lightbox.service' -ForegroundColor Cyan
    Invoke-Pi 'sudo systemctl restart lightbox && sleep 3 && systemctl is-active lightbox && journalctl -u lightbox -n 15 --no-pager'
}

Write-Host '==> Done' -ForegroundColor Green
