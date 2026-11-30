# A friend's TRMNL panel, with an old Note 10 as the bridge

> **Not needed any more (2026-11-29).** The friend's panel now calls the Pi straight over
> Tailscale Funnel (https) with a long random panel id; see `firmware/friend/`. Kept in case a
> relay is ever wanted again.


The friend's panel is driven by **your** recipe server, the same one your own
panel uses. The server keeps each panel's state apart (`?panel=friend` in the
panel's requests; recipe, page, battery, calendars, style, pairing), and the
friend's household pairs it from their own app. No second server, no Mealie
setup: the friend signs in to the recipe book app with Google and has their own
book.

The panel can't reach your Pi from their Wi-Fi, so an old Samsung Note 10 at
their home relays it over Tailscale. Nothing is opened to the internet.

```
Their home                                     Your home
TRMNL panel                                    Raspberry Pi 5
   |  plain HTTP on their Wi-Fi                   ^
   v                                              |
Note 10  :8001 ---- Tailscale (encrypted) ----> :8001  recipe server (all panels)
```

- The **Note 10** runs Tailscale and a small `socat` relay in Termux, started by
  Termux:Boot after every reboot.
- The **app** needs nothing here: it reaches the server over the internet
  already (Tailscale Funnel), as yours does.

## Order

1. **The friend**: installs the recipe book app and signs in with Google.
2. **Phone** (this folder), at your place over USB
   - Copy `relay.conf.example` to `relay.conf` and put in the Pi's Tailscale IP.
   - On the Note 10: turn on Developer options and USB debugging, connect it to
     Wi-Fi, and plug it into the PC.
   - Double-click `setup-phone.bat` and follow the prompts. It installs Termux,
     Termux:Boot and Tailscale, sets the battery options, installs the relay and
     tests it.
3. **Panel** (`..\..\firmware\friend`)
   - Copy `secrets.yaml.example` to `secrets.yaml` and put in **their** Wi-Fi.
   - Set `server_host` to the phone's fixed IP on their network (see below), then
     run `esphome run trmnl-recipes-friend.yaml` over USB. It is `panel: friend`.
4. **At their home**
   - Put the phone on their Wi-Fi and give it a fixed IP. Either set a DHCP
     reservation on their router, or on the phone go to Settings > Connections >
     Wi-Fi > gear > View more > IP settings: Static. It must match `server_host`.
   - Plug it into a charger and leave it.
   - Press a button on the panel: it shows a pairing QR and code. The friend
     scans it (or types the code in Settings > the kitchen screen) and the panel
     is theirs. Holding KEY1 for 8 seconds brings the QR back any time.

## Manual checks on the phone (One UI)

- Settings > Battery > Background usage limits: put Termux, Termux:Boot and
  Tailscale under **Never sleeping apps**.
- Settings > Battery > More battery settings > **Protect battery** ON (85%). The
  script tries to turn this on; confirm it.
- Tailscale > Settings: **Always-on VPN** ON. The script tries this too.
- Leave the phone face-up somewhere cool, not under cushions or in a closed box.

## Maintenance

- Relay log: in Termux run `cat ~/recipe-relay.log`. Restart it with
  `start-relay.sh`.
- Pi moved to a new Tailscale IP: update `PI_TS_IP` in relay.conf and run
  `setup-phone.bat` again (or edit `~/.config/recipe-relay/relay.conf` in Termux).
- Optional: in the Tailscale admin console, add an ACL so the phone can only
  reach the Pi on port 8001.
- The second server copy from the earlier plan (`../recipe-server-friend`) was
  removed on 2026-11-30.
