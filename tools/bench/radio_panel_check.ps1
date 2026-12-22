# radio_panel_check.ps1 - run the web page's read-only radio panel against the real radio, unattended, on the bench
# laptop: grant http://127.0.0.1:8787 the TH-D74 (USB 2166:600B) by the SerialAllowUsbDevicesForUrls policy (per
# user, removed again afterwards), serve Desktop\FrankWeb, start a separate headless Chrome with its own temporary
# profile, click Connect through the DevTools protocol (cdp_radio_check.py), report, clean up everything it started.
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
param([string]$Web = "$env:USERPROFILE\Desktop\FrankWeb", [string]$Out = "$env:TEMP\frankcheck\out", [switch]$Headed)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$key = "HKCU:\Software\Policies\Google\Chrome"; $name = "SerialAllowUsbDevicesForUrls"
$hadKey = Test-Path $key
$prior = if ($hadKey) { (Get-ItemProperty $key -Name $name -ErrorAction SilentlyContinue).$name } else { $null }
$prof = "$env:TEMP\frankweb-cdp-profile"
$srv = $null; $chrome = $null
try {
  if (-not $hadKey) { New-Item -Path $key -Force | Out-Null }
  Set-ItemProperty -Path $key -Name $name -Value '[{"devices":[{"vendor_id":8550,"product_id":24587}],"urls":["http://127.0.0.1:8787"]}]'
  $srv = Start-Process python -ArgumentList "serve.py","--port","8787","--bind","127.0.0.1" -WorkingDirectory $Web -PassThru -WindowStyle Hidden
  Start-Sleep -Seconds 2
  $args = @("--remote-debugging-port=9333", "--user-data-dir=$prof", "--no-first-run", "--no-default-browser-check")
  if (-not $Headed) { $args += "--headless=new" }
  $args += "http://127.0.0.1:8787/"
  $chrome = Start-Process "C:\Program Files\Google\Chrome\Application\chrome.exe" -ArgumentList $args -PassThru
  python "$here\cdp_radio_check.py" 9333 $Out
} finally {
  if ($chrome) { & taskkill /T /F /PID $chrome.Id 2>$null | Out-Null }
  if ($srv) { & taskkill /T /F /PID $srv.Id 2>$null | Out-Null }
  if ($prior) { Set-ItemProperty -Path $key -Name $name -Value $prior }
  else { Remove-ItemProperty -Path $key -Name $name -ErrorAction SilentlyContinue
         if (-not $hadKey) { Remove-Item -Path $key -Force -ErrorAction SilentlyContinue } }
  Start-Sleep -Seconds 1
  Remove-Item -Recurse -Force $prof -ErrorAction SilentlyContinue
  $left = (Get-ItemProperty $key -Name $name -ErrorAction SilentlyContinue).$name
  Write-Output ("cleanup: policy " + $(if ($left -eq $prior) { "restored" } else { "NOT restored" }) + ", chrome + server stopped")
}
