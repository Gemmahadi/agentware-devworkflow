"""Record the BuildDoctor demo video.

Launches Xvfb, a tkinter terminal window running demo/demo.sh, and
ffmpeg (x11grab) on the same display. The demo script does one full
unsupervised run on examples/ci-failure.txt with the live model, then
the kill-switch demo (exit 130).

CRITICAL: every subprocess inherits os.environ explicitly. The egress
proxy variables live in the environment; wiping them breaks the live
model call (that is what killed the first build's demo).

Usage: python3 demo/record.py
Output: demo/builddoctor-demo.mp4 (1280x720, <= 3 min)
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DISPLAY = ":99"
VIDEO = ROOT / "demo" / "builddoctor-demo.mp4"
DONE = ROOT / "demo" / ".demo-done"
MAX_WAIT_S = 240


def start(cmd: list[str], **kw) -> subprocess.Popen:
    # env=os.environ is deliberate: inherit the egress proxy + API key.
    return subprocess.Popen(cmd, env=os.environ, **kw)


def main() -> int:
    DONE.unlink(missing_ok=True)
    VIDEO.unlink(missing_ok=True)
    xvfb = start(["Xvfb", DISPLAY, "-screen", "0", "1280x720x24"])
    time.sleep(2)
    ffmpeg = start([
        "ffmpeg", "-y", "-f", "x11grab", "-video_size", "1280x720",
        "-framerate", "15", "-i", f"{DISPLAY}.0",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23",
        str(VIDEO),
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    # Terminal window (tkinter; no xterm installed in this VM).
    term_env = dict(os.environ)
    term_env["DISPLAY"] = DISPLAY
    term = subprocess.Popen(
        [sys.executable, str(ROOT / "demo" / "term.py")],
        env=term_env)
    deadline = time.time() + MAX_WAIT_S
    while time.time() < deadline:
        if DONE.exists():
            break
        if term.poll() is not None:
            break
        time.sleep(1)
    # Let the final frame settle, then stop the recorder.
    time.sleep(2)
    ffmpeg.terminate()
    try:
        ffmpeg.wait(timeout=15)
    except subprocess.TimeoutExpired:
        ffmpeg.kill()
    term.terminate()
    xvfb.terminate()
    if not VIDEO.exists() or VIDEO.stat().st_size == 0:
        print("ERROR: no video produced", file=sys.stderr)
        return 1
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(VIDEO)],
        capture_output=True, text=True)
    duration = float(probe.stdout.strip() or 0)
    print(f"video: {VIDEO} ({VIDEO.stat().st_size} bytes, "
          f"{duration:.1f}s)")
    if duration > 180:
        print("WARNING: video exceeds 3 minutes", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
