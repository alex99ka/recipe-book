# Sets up the Note 10 as the friend's recipe relay, over ADB from this PC.
# Start it with setup-phone.bat (double-click) with the phone plugged in by USB.
#
# What it does:
#   1. finds the phone over ADB
#   2. installs Termux + Termux:Boot (GitHub builds; they must come from the same source)
#   3. has you install Tailscale from the Play Store and log in to your tailnet
#   4. exempts all three from battery optimisation, turns on 85% battery protection
#   5. copies the relay scripts to the phone and runs them inside Termux
#   6. checks the relay reaches the Pi and prints the phone's Wi-Fi IP

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$adb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'
$remoteDir = '/sdcard/Download/recipe-relay'

function Step($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Fail($t) { Write-Host ""; Write-Host "STOPPED: $t" -ForegroundColor Red; exit 1 }
function Invoke-Adb { & $adb @args 2>&1 | Out-String }
function AdbShell([string]$cmd) { (& $adb shell $cmd 2>&1 | Out-String).Trim() }
function Installed($pkg) { (AdbShell "pm path $pkg") -like 'package:*' }
function Wait-User($t) { Read-Host "   $t  [Enter]" | Out-Null }

# ---------------------------------------------------------------- checks
if (-not (Test-Path $adb)) { Fail "adb not found at $adb (Android SDK platform-tools)." }
$conf = Join-Path $here 'relay.conf'
if (-not (Test-Path $conf)) { Fail "relay.conf missing. Copy relay.conf.example to relay.conf and set PI_TS_IP." }
if ((Get-Content $conf -Raw) -match 'PI_TS_IP=100\.64\.0\.1\b') { Fail "relay.conf still has the example PI_TS_IP. Put the Pi's real Tailscale IP (tailscale ip -4 on the Pi)." }

Step "Looking for the phone"
& $adb start-server | Out-Null
$devices = (& $adb devices) -split "`n" | Where-Object { $_ -match "`t" }
if ($devices.Count -eq 0) {
  Fail "No phone. On the Note 10: Settings > About phone > Software information > tap Build number 7x, then Developer options > USB debugging ON. Plug in and accept the prompt on the phone."
}
if ($devices -match 'unauthorized') { Fail "Phone found but not authorised. Unlock it and tap Allow on the USB debugging prompt, then run again." }
if ($devices.Count -gt 1) { Fail "More than one Android device connected. Leave only the Note 10 plugged in." }
$model = AdbShell 'getprop ro.product.model'
$android = AdbShell 'getprop ro.build.version.release'
Write-Host "   found $model, Android $android"

# ---------------------------------------------------------------- Termux
$tmp = Join-Path $env:TEMP 'recipe-relay-apks'
New-Item -ItemType Directory -Force $tmp | Out-Null

# Patterns in order of preference; the first that matches an asset wins.
function Get-LatestApk($repo, [string[]]$patterns) {
  $rel = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/latest" -Headers @{ 'User-Agent' = 'recipe-relay-setup' }
  $asset = $null
  foreach ($pat in $patterns) {
    $asset = $rel.assets | Where-Object { $_.name -match $pat } | Select-Object -First 1
    if ($asset) { break }
  }
  if (-not $asset) { Fail "No suitable APK in $repo $($rel.tag_name): $(($rel.assets.name) -join ', ')" }
  $out = Join-Path $tmp $asset.name
  if (-not (Test-Path $out)) {
    Write-Host "   downloading $($asset.name)"
    Invoke-WebRequest $asset.browser_download_url -OutFile $out -UseBasicParsing
  }
  return $out
}

Step "Termux and Termux:Boot"
if (Installed 'com.termux') {
  Write-Host "   Termux already installed - keeping it"
} else {
  $apk = Get-LatestApk 'termux/termux-app' @('android-7.*arm64-v8a\.apk$', 'arm64-v8a\.apk$', 'universal\.apk$')
  $r = Invoke-Adb install -r $apk
  if ($r -notmatch 'Success') { Fail "Termux install failed: $r" }
}
if (Installed 'com.termux.boot') {
  Write-Host "   Termux:Boot already installed"
} else {
  $apk = Get-LatestApk 'termux/termux-boot' @('android-7.*\.apk$', 'github.*\.apk$', '\.apk$')
  $r = Invoke-Adb install -r $apk
  if ($r -match 'SIGNATURE|UPDATE_INCOMPATIBLE|INCONSISTENT_CERTIFICATES|SHARED_USER') {
    Fail "Termux:Boot does not match the installed Termux (different source, e.g. Play Store). Uninstall Termux on the phone and run this again."
  }
  if ($r -notmatch 'Success') { Fail "Termux:Boot install failed: $r" }
}

# ---------------------------------------------------------------- Tailscale
Step "Tailscale"
if (-not (Installed 'com.tailscale.ipn')) {
  AdbShell 'am start -a android.intent.action.VIEW -d market://details?id=com.tailscale.ipn' | Out-Null
  Wait-User "The Play Store opened on the phone. Install Tailscale, then come back"
  if (-not (Installed 'com.tailscale.ipn')) { Fail "Tailscale still not installed." }
}
AdbShell 'monkey -p com.tailscale.ipn -c android.intent.category.LAUNCHER 1' | Out-Null
Wait-User "On the phone: log in to Tailscale with YOUR account (same tailnet as the Pi), accept the VPN prompt, and check it says Connected"

# ---------------------------------------------------------------- Android settings
Step "Battery and background settings"
foreach ($p in 'com.termux', 'com.termux.boot', 'com.tailscale.ipn') {
  AdbShell "dumpsys deviceidle whitelist +$p" | Out-Null
  AdbShell "cmd appops set $p RUN_ANY_IN_BACKGROUND allow" | Out-Null
}
AdbShell 'pm grant com.termux android.permission.READ_EXTERNAL_STORAGE' | Out-Null
AdbShell 'pm grant com.termux android.permission.WRITE_EXTERNAL_STORAGE' | Out-Null
# Best effort: these keys exist on One UI but are not guaranteed on every build.
AdbShell 'settings put global protect_battery 1' | Out-Null          # stop charging at 85%
AdbShell 'settings put secure always_on_vpn_app com.tailscale.ipn' | Out-Null
AdbShell 'settings put secure always_on_vpn_lockdown 0' | Out-Null
Write-Host "   done (check Settings > Battery > More battery settings > Protect battery is ON)"

# ---------------------------------------------------------------- scripts
Step "Copying the relay to the phone"
AdbShell "rm -rf $remoteDir; mkdir -p $remoteDir" | Out-Null
foreach ($f in 'relay.conf', 'start-relay.sh', 'termux-setup.sh') {
  $r = Invoke-Adb push (Join-Path $here $f) "$remoteDir/$f"
  if ($r -notmatch 'pushed') { Fail "Could not copy $f : $r" }
}
# Windows line endings would break the shell scripts.
AdbShell "sed -i 's/\r$//' $remoteDir/*.sh $remoteDir/relay.conf" | Out-Null

Step "Opening Termux:Boot once (Android only runs boot apps that were opened once)"
AdbShell 'am start -n com.termux.boot/.BootActivity' | Out-Null
Start-Sleep 3

Step "Running the setup inside Termux"
AdbShell 'input keyevent KEYCODE_WAKEUP' | Out-Null
AdbShell 'am start -n com.termux/.app.TermuxActivity' | Out-Null
Wait-User "Unlock the phone. Termux is open. Wait until it shows a `$ prompt (first start takes ~30 s), then come back"
AdbShell 'am start -n com.termux/.app.TermuxActivity' | Out-Null
Start-Sleep 1
AdbShell "input text 'bash%s$remoteDir/termux-setup.sh'" | Out-Null
AdbShell 'input keyevent 66' | Out-Null
Write-Host "   typed the command in Termux; waiting for it to finish (up to 15 minutes)..."
Write-Host "   if Termux asks a question, answer it on the phone"

$result = $null
for ($i = 0; $i -lt 180; $i++) {
  Start-Sleep 5
  $out = AdbShell "cat $remoteDir/result.txt 2>/dev/null"
  if ($out -match '^[01]$') { $result = $out; break }
}
if ($null -eq $result) { Fail "Termux setup did not finish. Look at the Termux screen on the phone for the error." }

# ---------------------------------------------------------------- result
$ipLine = AdbShell 'ip -f inet addr show wlan0'
$ip = if ($ipLine -match 'inet (\d+\.\d+\.\d+\.\d+)') { $Matches[1] } else { '(not on Wi-Fi?)' }

Step "Result"
if ($result -eq '1') {
  Write-Host "   Relay is up and reaches the Pi." -ForegroundColor Green
} else {
  Write-Host "   Relay installed, but the Pi did not answer. See the Termux screen." -ForegroundColor Yellow
  Write-Host "   (Normal if you are testing before the friend's server is running on the Pi.)"
}
Write-Host ""
Write-Host "   Phone's Wi-Fi IP right now: $ip"
Write-Host "   On THEIR Wi-Fi it will get a different IP. At their place, give it a fixed one:"
Write-Host "   either a DHCP reservation on their router, or on the phone:"
Write-Host "   Settings > Connections > Wi-Fi > their network (gear) > View more > IP settings: Static."
Write-Host "   That IP goes into firmware/friend/trmnl-recipes-friend.yaml as server_host."
Write-Host ""
Write-Host "   Then from any device on their Wi-Fi:"
Write-Host "     http://<phone-ip>:8001   their recipe display page"
# (Mealie is not relayed: the friend adds recipes in the app.)
