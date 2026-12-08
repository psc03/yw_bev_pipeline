"""Install the exact official Blender build used by the project's Dockerfile."""
import hashlib
from pathlib import Path
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".pixi" / "tools"
NAME = "blender-3.6.5-linux-x64"
SHA256 = "05b2e56249a92b856c8b7b4d77c65e245702aaa81d9b4f34734ec09bbcedf42b"
URL = f"https://download.blender.org/release/Blender3.6/{NAME}.tar.xz"

if (TOOLS / NAME / "blender").is_file():
    print(f"Blender already installed: {TOOLS / NAME}")
else:
    TOOLS.mkdir(parents=True, exist_ok=True)
    archive = TOOLS / f"{NAME}.tar.xz"
    if not archive.is_file():
        partial = archive.with_suffix(archive.suffix + ".part")
        print(f"Downloading {URL}", flush=True)
        with urllib.request.urlopen(URL, timeout=120) as response, partial.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                out.write(chunk)
        partial.replace(archive)
    digest = hashlib.sha256()
    with archive.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != SHA256:
        raise RuntimeError(f"SHA256 mismatch: remove {archive} and retry")
    print("SHA256 verified; extracting Blender", flush=True)
    with tarfile.open(archive) as tar:
        tar.extractall(TOOLS, filter="data")
    print(f"Installed Blender: {TOOLS / NAME}")
