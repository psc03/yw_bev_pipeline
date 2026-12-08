"""Extract Ubuntu 22.04's Xvfb locally without changing system packages."""
import hashlib
from pathlib import Path
import subprocess
import urllib.request

TOOLS = Path(__file__).resolve().parents[1] / ".pixi" / "tools"
DEST = TOOLS / "xvfb"
NAME = "xvfb_21.1.4-2ubuntu1.7~22.04.16_amd64.deb"
URL = "https://mirrors.ustc.edu.cn/ubuntu/pool/universe/x/xorg-server/" + NAME
SHA256 = "f857020815dd091b4331cc45b37550a92480178c2931c76b486af2202e4271ec"
if (DEST / "usr/bin/Xvfb").is_file():
    print("Local Xvfb already installed")
else:
    TOOLS.mkdir(parents=True, exist_ok=True)
    archive = TOOLS / NAME
    if not archive.exists():
        print(f"Downloading {URL}", flush=True)
        with urllib.request.urlopen(URL, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise RuntimeError("Xvfb SHA256 mismatch")
        archive.write_bytes(data)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise RuntimeError(f"Xvfb SHA256 mismatch: {archive}")
    subprocess.run(["dpkg-deb", "-x", str(archive), str(DEST)], check=True)
    print("Installed local Xvfb (Ubuntu 22.04 amd64)")
