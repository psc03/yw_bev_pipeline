"""Run a command with a private temporary Xvfb display; stop Xvfb on exit."""
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile

if len(sys.argv) < 2:
    raise SystemExit("Usage: pixi run headless COMMAND [ARGS...]")
root = Path(__file__).resolve().parents[1]
xvfb = root / ".pixi/tools/xvfb/usr/bin/Xvfb"
read_fd, write_fd = os.pipe()
with tempfile.TemporaryFile(mode="w+b") as log:
    server = subprocess.Popen(
        [str(xvfb), "-displayfd", str(write_fd), "-screen", "0", "1280x720x24", "-nolisten", "tcp", "-ac"],
        pass_fds=(write_fd,), stdout=log, stderr=log,
    )
    os.close(write_fd)
    try:
        ready, _, _ = select.select([read_fd], [], [], 20)
        display = os.read(read_fd, 64).decode().strip() if ready else ""
        if not display or server.poll() is not None:
            log.seek(0)
            raise RuntimeError("Xvfb failed to start:\n" + log.read().decode(errors="replace"))
        env = os.environ.copy()
        env["DISPLAY"] = f":{display}"
        result = subprocess.run(sys.argv[1:], env=env)
        raise SystemExit(result.returncode)
    finally:
        os.close(read_fd)
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
