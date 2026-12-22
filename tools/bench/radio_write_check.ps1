# radio_write_check.ps1 - run the wizard's step 6 (write over USB) and step 8 (check) against the real radio on the
# bench laptop, the same way radio_panel_check.ps1 runs the read-only panel: grant http://127.0.0.1:8787 the TH-D74
# (USB 2166:600B) by the per-user SerialAllowUsbDevicesForUrls policy, serve Desktop\FrankWeb, start a separate
# headless Chrome with its own temporary profile, drive the page over the DevTools protocol (cdp_radio_write.py),
# print its JSON, then remove the policy, the profile, Chrome and the server, and say so.
#
#   radio_write_check.ps1 -Call N0CALL -DmrId 3112345 [-NxdnId 1234] [-P25Id N] [-Slot 2] [-Cc 1] [-Memo M]
#                         [-Entry 1-6] [-Fav "DMR:3101:Alabama"[,"YSF:2"]] [-DryRun] [-Headed] [-Web DIR] [-Out DIR]
#
# -DryRun reads the radio, shows the plan (old -> new) and the step-8 table, and writes NOTHING. Values are taken
# from the command line at run time only; nothing here stores them. Never run it while anything else (MCP-D74, a
# CAT bridge, another Chrome on the page) holds the radio's port.
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
param(
  [Parameter(Mandatory = $true)][string]$Call,
  [Parameter(Mandatory = $true)][string]$DmrId,
  [string]$NxdnId = "", [string]$P25Id = "", [ValidateSet(1, 2)][int]$Slot = 2, [string]$Cc = "1",
  [string]$Memo = "", [int]$Entry = 0, [string[]]$Fav = @(),
  [switch]$DryRun, [switch]$Headed,
  [string]$Web = "$env:USERPROFILE\Desktop\FrankWeb", [string]$Out = "$env:TEMP\frankcheck\write")
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$key = "HKCU:\Software\Policies\Google\Chrome"; $name = "SerialAllowUsbDevicesForUrls"
$hadKey = Test-Path $key
$prior = if ($hadKey) { (Get-ItemProperty $key -Name $name -ErrorAction SilentlyContinue).$name } else { $null }
$prof = "$env:TEMP\frankweb-cdp-write-profile"
$srv = $null; $chrome = $null; $rc = 1
$py = @("$here\cdp_radio_write.py", "9334", $Out, "--call", $Call, "--dmr-id", $DmrId, "--slot", "$Slot", "--cc", $Cc)
if ($NxdnId) { $py += @("--nxdn-id", $NxdnId) }
if ($P25Id) { $py += @("--p25-id", $P25Id) }
if ($Memo) { $py += @("--memo", $Memo) }
if ($Entry -gt 0) { $py += @("--entry", "$Entry") }
foreach ($f in $Fav) { $py += @("--fav", $f) }
if ($DryRun) { $py += "--dry-run" }
try {
  if (-not $hadKey) { New-Item -Path $key -Force | Out-Null }
  Set-ItemProperty -Path $key -Name $name -Value '[{"devices":[{"vendor_id":8550,"product_id":24587}],"urls":["http://127.0.0.1:8787"]}]'
  $srv = Start-Process python -ArgumentList "serve.py","--port","8787","--bind","127.0.0.1" -WorkingDirectory $Web -PassThru -WindowStyle Hidden
  Start-Sleep -Seconds 2
  $args = @("--remote-debugging-port=9334", "--user-data-dir=$prof", "--no-first-run", "--no-default-browser-check")
  if (-not $Headed) { $args += "--headless=new" }
  $args += "http://127.0.0.1:8787/"
  $chrome = Start-Process "C:\Program Files\Google\Chrome\Application\chrome.exe" -ArgumentList $args -PassThru
  & python @py
  $rc = $LASTEXITCODE
} finally {
  if ($chrome) { & taskkill /T /F /PID $chrome.Id 2>$null | Out-Null }
  if ($srv) { & taskkill /T /F /PID $srv.Id 2>$null | Out-Null }
  if ($prior) { Set-ItemProperty -Path $key -Name $name -Value $prior }
  else { Remove-ItemProperty -Path $key -Name $name -ErrorAction SilentlyContinue
         if (-not $hadKey) { Remove-Item -Path $key -Force -ErrorAction SilentlyContinue } }
  Start-Sleep -Seconds 1
  Remove-Item -Recurse -Force $prof -ErrorAction SilentlyContinue
  $left = (Get-ItemProperty $key -Name $name -ErrorAction SilentlyContinue).$name
  $profGone = -not (Test-Path $prof)
  Write-Output ("cleanup: policy " + $(if ($left -eq $prior) { "restored" } else { "NOT restored" }) +
                ", profile " + $(if ($profGone) { "removed" } else { "NOT removed" }) + ", chrome + server stopped")
}
exit $rc
