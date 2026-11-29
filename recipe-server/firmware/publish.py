"""Builds a panel's firmware and puts it on the Pi, where that panel installs
it by itself on its next wake (server: api._update_due, /device/firmware.*).

    ..\\server\\.venv\\Scripts\\python publish.py friend     # or: home

Bump fw_version in trmnl-recipes.yaml first: a panel only updates when the
server's version differs from its own (so publishing an older build rolls back).
"""
import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
PI = "alex99ka@pi5-home-server.local"
KEY = str(Path.home() / ".ssh" / "pi5")
DEST = "docker/trmnl-recipes/deploy/recipe-server/firmware"
PANELS = {"home": (HERE / "trmnl-recipes.yaml", "trmnl-recipes"),
          "friend": (HERE / "friend" / "trmnl-recipes-friend.yaml", "trmnl-recipes-friend")}


def secret(path: Path, name: str) -> str:
    m = re.search(rf'^{name}:\s*"?([^"\n]+?)"?\s*$', path.read_text(encoding="utf-8"), re.M)
    if not m:
        sys.exit(f"{name} missing in {path}")
    return m.group(1)


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    if which not in PANELS:
        sys.exit("usage: publish.py home|friend")
    yaml, name = PANELS[which]
    panel = secret(HERE / "friend" / "secrets.yaml", "friend_panel") if which == "friend" else ""
    version = re.search(r'^\s*fw_version:\s*"?([^"\n]+?)"?\s*$',
                        (HERE / "trmnl-recipes.yaml").read_text(encoding="utf-8"), re.M).group(1)
    if not all((HERE / n).exists() for n in ("setup-screen.png", "setup-screen-2.png")):
        subprocess.run([sys.executable, str(HERE / "setup_screen.py")], check=True)
    subprocess.run(["esphome", "compile", str(yaml)], check=True)
    bins = sorted((yaml.parent / ".esphome" / "build" / name).rglob("firmware.ota.bin"),
                  key=lambda p: p.stat().st_mtime)
    if not bins:
        sys.exit("no firmware.ota.bin after compiling")
    data = bins[-1].read_bytes()
    md5 = hashlib.md5(data).hexdigest()
    query = f"?panel={panel}" if panel else ""
    manifest = ('{"name": "alex99ka.trmnl-recipes", "version": "%s", "builds": [{"chipFamily": "ESP32-S3", '
                '"ota": {"path": "/device/firmware.bin%s", "md5": "%s"}}]}' % (version, query, md5))
    folder = f"{DEST}/{panel or 'home'}"
    ssh = ["ssh", "-i", KEY, PI]
    with tempfile.TemporaryDirectory() as tmp:
        m = Path(tmp) / "manifest.json"
        m.write_text(manifest, encoding="utf-8")
        subprocess.run(ssh + [f"mkdir -p {folder}"], check=True)
        # The build first, then the manifest that points at it.
        subprocess.run(ssh + [f"cat > {folder}/firmware.bin"], input=data, check=True)
        got = subprocess.run(ssh + [f"md5sum {folder}/firmware.bin"], capture_output=True, text=True,
                             check=True).stdout.split()[0]
        if got != md5:
            sys.exit(f"upload damaged: {got} != {md5}")
        subprocess.run(ssh + [f"cat > {folder}/manifest.json"], input=m.read_bytes(), check=True)
    print(f"published {which} {version} ({len(data)} bytes, md5 {md5}); it installs on the panel's next wake")


if __name__ == "__main__":
    main()
