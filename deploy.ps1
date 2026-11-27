<#
.SYNOPSIS
  Builds the web UI, deploys the lightbox code to the Raspberry Pi and restarts the service.

.EXAMPLE
  .\deploy.ps1                   # build web UI, copy code, restart lightbox.service
  .\deploy.ps1 -NoRestart        # build + copy only
  .\deploy.ps1 -SkipBuild        # reuse the existing web/dist
  .\deploy.ps1 -InstallService   # also install systemd/lightbox.service and reload systemd
  .\deploy.ps1 -InstallDeps      # also install mpv, flask and waitress on the Pi

  Never touches /srv/lightbox/lightbox_config.py (settings live only on the Pi)
  or /srv/lightbox/data (songs and sequences).
#>
param(
    [string]$PiHost = 'pi@10.85.125.40',
    [string]$RemoteDir = '/srv/lightbox',
    [switch]$NoRestart,
    [switch]$SkipBuild,
    [switch]$InstallService,
    [switch]$InstallDeps
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Invoke-Pi([string]$cmd) {
    ssh -o BatchMode=yes $PiHost $cmd
    if ($LASTEXITCODE -ne 0) { throw "Remote command failed ($LASTEXITCODE): $cmd" }
}

if (-not $SkipBuild) {
    Write-Host '==> Building web UI' -ForegroundColor Cyan
    Push-Location web
    try {
        if (-not (Test-Path node_modules)) {
            npm ci
            if ($LASTEXITCODE -ne 0) { throw 'npm ci failed' }
        }
        npm run build
        if ($LASTEXITCODE -ne 0) { throw 'web build failed' }
    } finally {
        Pop-Location
    }
}
if (-not (Test-Path web/dist/index.html)) { throw 'web/dist is missing; run without -SkipBuild' }

if ($InstallDeps) {
    Write-Host '==> Installing dependencies on the Pi' -ForegroundColor Cyan
    # The service runs /usr/bin/python as root, so install for that interpreter.
    Invoke-Pi 'sudo apt-get update -qq && sudo apt-get install -y -qq mpv python3-pip && sudo /usr/bin/python -m pip install --upgrade flask waitress'
}

Write-Host "==> Copying code to ${PiHost}:$RemoteDir" -ForegroundColor Cyan
Invoke-Pi "mkdir -p $RemoteDir/tools $RemoteDir/app $RemoteDir/web $RemoteDir/data && rm -rf $RemoteDir/web/dist"
scp -o BatchMode=yes lightbox.py lightbox_config.example.py "${PiHost}:$RemoteDir/"
if ($LASTEXITCODE -ne 0) { throw 'scp failed' }
scp -o BatchMode=yes app/*.py "${PiHost}:$RemoteDir/app/"
if ($LASTEXITCODE -ne 0) { throw 'scp of app failed' }
scp -o BatchMode=yes tools/*.py "${PiHost}:$RemoteDir/tools/"
if ($LASTEXITCODE -ne 0) { throw 'scp of tools failed' }
scp -o BatchMode=yes -r web/dist "${PiHost}:$RemoteDir/web/"
if ($LASTEXITCODE -ne 0) { throw 'scp of web UI failed' }

if ($InstallService) {
    Write-Host '==> Installing systemd unit' -ForegroundColor Cyan
    scp -o BatchMode=yes systemd/lightbox.service "${PiHost}:/tmp/lightbox.service"
    if ($LASTEXITCODE -ne 0) { throw 'scp of service file failed' }
    Invoke-Pi 'sudo install -m 644 /tmp/lightbox.service /lib/systemd/system/lightbox.service && sudo systemctl daemon-reload && sudo systemctl enable lightbox'
}

if (-not $NoRestart) {
    Write-Host '==> Restarting lightbox.service' -ForegroundColor Cyan
    Invoke-Pi 'sudo systemctl restart lightbox && sleep 4 && systemctl is-active lightbox && journalctl -u lightbox -n 15 --no-pager'
}

$ip = $PiHost -replace '^.*@', ''
Write-Host "==> Done. Web UI: http://${ip}:8080/" -ForegroundColor Green
