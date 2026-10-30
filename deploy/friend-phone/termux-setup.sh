#!/data/data/com.termux/files/usr/bin/bash
# Runs once inside Termux. setup-phone.ps1 copies this folder to
# /sdcard/Download/recipe-relay and types the command that starts it.
set -e

SRC=/sdcard/Download/recipe-relay

echo "== Updating Termux packages (a few minutes on first run)"
export DEBIAN_FRONTEND=noninteractive
pkg update -y -o Dpkg::Options::=--force-confnew
pkg upgrade -y -o Dpkg::Options::=--force-confnew
pkg install -y socat curl procps

echo "== Installing the relay"
mkdir -p "$HOME/.config/recipe-relay" "$HOME/.termux/boot"
cp "$SRC/relay.conf" "$HOME/.config/recipe-relay/relay.conf"
cp "$SRC/start-relay.sh" "$HOME/.termux/boot/start-relay.sh"
chmod 700 "$HOME/.termux/boot/start-relay.sh"
# Same script on the PATH, for restarting by hand: `start-relay.sh`
mkdir -p "$HOME/bin"
ln -sf "$HOME/.termux/boot/start-relay.sh" "$HOME/bin/start-relay.sh"
grep -q 'HOME/bin' "$HOME/.bashrc" 2>/dev/null || echo 'export PATH="$HOME/bin:$PATH"' >> "$HOME/.bashrc"

echo "== Starting it"
sh "$HOME/.termux/boot/start-relay.sh"
sleep 4

# shellcheck disable=SC1091
. "$HOME/.config/recipe-relay/relay.conf"
ok=1
for pair in $FORWARDS; do
  p=${pair%%:*}
  code=$(curl -s -o /dev/null -m 15 -w '%{http_code}' "http://127.0.0.1:$p/" || true)
  if [ "$code" = "000" ]; then
    echo "   port $p -> Pi: NO ANSWER (is Tailscale connected on this phone, and is the Pi's service up?)"
    ok=0
  else
    echo "   port $p -> Pi: OK (HTTP $code)"
  fi
done

echo
if [ $ok = 1 ]; then echo "RELAY-SETUP-DONE: OK"; else echo "RELAY-SETUP-DONE: CHECK-ABOVE"; fi
# setup-phone.ps1 waits for this file.
echo $ok > "$SRC/result.txt"
