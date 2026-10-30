#!/data/data/com.termux/files/usr/bin/sh
# Runs inside Termux on the Note 10. Termux:Boot starts it after every reboot
# (it lives in ~/.termux/boot/). Safe to run by hand too: it replaces any
# relay that is already running.
#
# For each "local:remote" pair in FORWARDS it listens on the phone's Wi-Fi at
# the local port and forwards every connection to the Pi's Tailscale address at
# the remote port. Android routes 100.x traffic through the Tailscale app.

CONF="$HOME/.config/recipe-relay/relay.conf"
LOG="$HOME/recipe-relay.log"

# Keep the CPU awake so Android does not freeze the relay while the screen is off.
termux-wake-lock

# shellcheck disable=SC1090
. "$CONF"

# Stop old copies (the loops first, so they do not restart socat).
pkill -f "recipe-relay-loop" 2>/dev/null
pkill -f "socat TCP-LISTEN" 2>/dev/null
sleep 1

echo "$(date '+%F %T') starting relay to $PI_TS_IP: $FORWARDS" >> "$LOG"

for pair in $FORWARDS; do
  local_port=${pair%%:*}
  remote_port=${pair##*:}
  # The loop restarts socat if it ever exits (e.g. Wi-Fi dropped).
  # "recipe-relay-loop" in argv0 lets the pkill above find these loops.
  nohup sh -c '
    while true; do
      socat TCP-LISTEN:'"$local_port"',fork,reuseaddr \
            TCP:'"$PI_TS_IP"':'"$remote_port"',connect-timeout=10
      echo "$(date "+%F %T") socat '"$local_port"' exited, restarting" >> '"$LOG"'
      sleep 5
    done
  ' recipe-relay-loop >/dev/null 2>&1 &
done

# Keep the log small.
tail -n 200 "$LOG" > "$LOG.tmp" 2>/dev/null && mv "$LOG.tmp" "$LOG"
