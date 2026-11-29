# Puts the friend's recipe server on your Pi and joins the Pi to Tailscale.
# Run from this PC with setup-pi.bat (double-click). Uses your existing SSH key.
#
#   1. finds where deploy/recipe-server lives on the Pi
#   2. copies this folder (compose file + .env) next to it
#   3. installs Tailscale on the Pi if missing and logs it in (you open a link)
#      --accept-dns=false so the Pi keeps using its own Pi-hole
#   4. starts the friend's server (port 8002) and checks it answers
#   5. writes the Pi's Tailscale IP into ..\friend-phone\relay.conf

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$key = Join-Path $env:USERPROFILE '.ssh\pi5'
$pi = 'alex99ka@pi5-home-server.local'
$ssh = @('-i', $key, '-o', 'ConnectTimeout=10')

function Step($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Fail($t) { Write-Host ""; Write-Host "STOPPED: $t" -ForegroundColor Red; exit 1 }
function OnPi([string]$cmd) { (& ssh @ssh $pi $cmd 2>&1 | Out-String).Trim() }

if (-not (Test-Path (Join-Path $here '.env'))) {
  Fail ".env missing. Copy .env.example to .env in this folder and fill it in (friend's Mealie token, their city, a DB password)."
}
if ((Get-Content (Join-Path $here '.env') -Raw) -match 'friends-mealie-api-token|change-me') {
  Fail ".env still has example values (Mealie token or change-me password)."
}

Step "Connecting to the Pi"
$whoami = OnPi 'whoami'
if ($LASTEXITCODE -ne 0) { Fail "SSH to $pi failed: $whoami" }

Step "Finding your recipe-server deployment"
$found = OnPi "find ~ -maxdepth 5 -path '*/deploy/recipe-server/docker-compose.yml' 2>/dev/null | head -1"
if (-not $found) { Fail "Could not find deploy/recipe-server/docker-compose.yml under the Pi's home folder." }
$deployDir = ($found -replace '/recipe-server/docker-compose.yml$', '')
$target = "$deployDir/recipe-server-friend"
Write-Host "   $deployDir  ->  $target"
if ((OnPi "test -d $deployDir/../server && echo ok") -ne 'ok') { Fail "No server/ folder next to $deployDir on the Pi." }

Step "Copying the friend's compose project"
OnPi "mkdir -p $target" | Out-Null
& scp @ssh (Join-Path $here 'docker-compose.yml') (Join-Path $here '.env') "${pi}:$target/"
if ($LASTEXITCODE -ne 0) { Fail "scp failed." }
OnPi "chmod 600 $target/.env" | Out-Null

Step "Tailscale on the Pi"
if ((OnPi 'command -v tailscale >/dev/null && echo yes') -ne 'yes') {
  Write-Host "   installing (asks for your sudo password if needed)"
  & ssh @ssh -t $pi 'curl -fsSL https://tailscale.com/install.sh | sh'
  if ($LASTEXITCODE -ne 0) { Fail "Tailscale install failed." }
}
$tsip = OnPi 'tailscale ip -4 2>/dev/null'
if ($tsip -notmatch '^100\.') {
  Write-Host "   logging in: open the link it prints, sign in with your account"
  & ssh @ssh -t $pi 'sudo tailscale up --accept-dns=false'
  $tsip = OnPi 'tailscale ip -4 2>/dev/null'
  if ($tsip -notmatch '^100\.') { Fail "Tailscale did not come up on the Pi." }
}
$tsip = ($tsip -split "`n")[0].Trim()
Write-Host "   Pi's Tailscale IP: $tsip"

Step "Starting the friend's recipe server (first build takes a few minutes)"
& ssh @ssh -t $pi "cd $target && docker compose up -d --build"
if ($LASTEXITCODE -ne 0) { Fail "docker compose failed. On the Pi: cd $target && docker compose logs" }
Start-Sleep 15
$code = OnPi "curl -s -o /dev/null -m 20 -w '%{http_code}' http://127.0.0.1:8002/"
Write-Host "   http://127.0.0.1:8002/ on the Pi answered: $code"
if ($code -eq '000') { Write-Host "   not answering yet; check: docker compose -f $target/docker-compose.yml logs" -ForegroundColor Yellow }

Step "Writing relay.conf for the phone"
$relayDir = Join-Path (Split-Path $here -Parent) 'friend-phone'
$relayConf = Join-Path $relayDir 'relay.conf'
if (-not (Test-Path $relayConf)) { Copy-Item (Join-Path $relayDir 'relay.conf.example') $relayConf }
$text = (Get-Content $relayConf -Raw) -replace '(?m)^PI_TS_IP=.*$', "PI_TS_IP=$tsip"
[IO.File]::WriteAllText($relayConf, $text)
Write-Host "   $relayConf -> PI_TS_IP=$tsip"

Write-Host ""
Write-Host "Done. Next: plug in the Note 10 and run ..\friend-phone\setup-phone.bat" -ForegroundColor Green
