"""Draws the panel's own setup screen (Wi-Fi name, password, a QR to join it)
into setup-screen.png, which the firmware embeds. Run before compiling:

    ..\\server\\.venv\\Scripts\\python setup_screen.py

The PNG holds the hotspot password (ap_password in secrets.yaml), so it is
git-ignored. Hebrew is laid out by Chrome, since Pillow here has no bidi.
"""
import base64
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import segno
from PIL import Image

HERE = Path(__file__).parent
SSID = "Recipe-Book-Setup"
FONT = HERE.parent / "server" / "static" / "fonts" / "Heebo.ttf"
CHROME = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
          r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]


def ap_password() -> str:
    m = re.search(r'^ap_password:\s*"?([^"\n]+?)"?\s*$',
                  (HERE / "secrets.yaml").read_text(encoding="utf-8"), re.M)
    if not m:
        sys.exit("ap_password missing in secrets.yaml")
    return m.group(1)


def wifi_qr(password: str) -> str:
    esc = lambda s: re.sub(r'([\\;,:"])', r"\\\1", s)
    return segno.make(f"WIFI:T:WPA;S:{esc(SSID)};P:{esc(password)};;", error="m") \
        .svg_data_uri(scale=7, border=1)


def html(password: str) -> str:
    font = base64.b64encode(FONT.read_bytes()).decode()
    return f"""<!doctype html><meta charset="utf-8">
<style>
@font-face {{ font-family: H; src: url(data:font/ttf;base64,{font}); }}
html, body {{ margin: 0; width: 800px; height: 480px; background: #fff; color: #000; overflow: hidden; }}
body {{ font-family: H; font-weight: 700; direction: rtl; display: flex; gap: 28px; padding: 28px 32px; box-sizing: border-box; }}
.text {{ flex: 1; }}
h1 {{ font-size: 38px; margin: 0 0 14px; font-weight: 800; }}
ol {{ margin: 0; padding-inline-start: 30px; font-size: 25px; line-height: 1.3; }}
li {{ margin-bottom: 12px; }}
.box {{ border: 3px solid #000; border-radius: 10px; padding: 6px 12px; margin-top: 6px;
        direction: ltr; text-align: left; font-size: 27px; font-weight: 700; }}
.box span {{ font-weight: 600; font-size: 21px; }}
.qr {{ width: 250px; text-align: center; font-size: 20px; padding-top: 60px; }}
.qr img {{ width: 250px; height: 250px; image-rendering: pixelated; }}
</style>
<div class="text">
  <h1>מחברים את המסך ל־Wi-Fi</h1>
  <ol>
    <li>מתחברים מהטלפון לרשת של המסך (או סורקים את הקוד):
      <div class="box"><span>Wi-Fi:</span> {SSID}<br><span>Password:</span> {password}</div></li>
    <li>בדף שנפתח בוחרים את <nobr>ה־Wi-Fi</nobr> של הבית ומקלידים את הסיסמה שלו.
      לא נפתח דף? גולשים ל־192.168.4.1</li>
    <li>המסך יציג קוד. סורקים אותו באפליקציית ספר המתכונים.</li>
  </ol>
</div>
<div class="qr"><img src="{wifi_qr(password)}"><br>סורקים כדי להתחבר</div>
"""


def html_joined(password: str) -> str:
    """Page 2, once a phone is on the hotspot: what to do on that phone now."""
    page = html(password)
    head, _ = page.split('<div class="text">', 1)
    url_qr = segno.make("http://192.168.4.1", error="m").svg_data_uri(scale=7, border=1)
    return head + f"""<div class="text">
  <h1>✓ הטלפון מחובר למסך</h1>
  <ol start="2">
    <li><b>בטלפון:</b> בדף שנפתח בוחרים את <nobr>ה־Wi-Fi</nobr> של הבית, מקלידים את הסיסמה שלו ושומרים.</li>
    <li>לא נפתח דף? סורקים את הקוד, או גולשים ל־<b>192.168.4.1</b></li>
    <li>אחרי השמירה המסך יציג קוד. סורקים אותו באפליקציית ספר המתכונים.</li>
  </ol>
  <div class="box" style="font-size:20px"><span>Wi-Fi:</span> {SSID} &nbsp; <span>Password:</span> {password}</div>
</div>
<div class="qr"><img src="{url_qr}"><br>סורקים לדף ההגדרה</div>
"""


def main():
    chrome = next((c for c in CHROME if Path(c).exists()), None) or shutil.which("chrome")
    if not chrome:
        sys.exit("needs Chrome or Edge")
    for build, name in ((html, "setup-screen.png"), (html_joined, "setup-screen-2.png")):
        with tempfile.TemporaryDirectory() as tmp:
            page, shot = Path(tmp) / "s.html", Path(tmp) / "s.png"
            page.write_text(build(ap_password()), encoding="utf-8")
            subprocess.run([chrome, "--headless", "--disable-gpu", "--hide-scrollbars",
                            "--force-device-scale-factor=1", "--window-size=800,480",
                            f"--user-data-dir={tmp}", f"--screenshot={shot}", page.as_uri()],
                           check=True, capture_output=True, timeout=60)
            img = Image.open(shot).convert("L").crop((0, 0, 800, 480))
            img.point(lambda v: 255 if v > 200 else 0).convert("1").save(HERE / name)
        print("wrote", HERE / name)


if __name__ == "__main__":
    main()
