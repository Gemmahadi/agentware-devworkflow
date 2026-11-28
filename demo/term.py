"""Minimal terminal window for the demo video (tkinter).

Runs the REAL demo script as a subprocess and streams its real
stdout/stderr into a Tk Text widget. No fake output: every line on
screen is produced by the actual commands. Used because no terminal
emulator is installed in this VM (apt is too slow through the proxy
to install xterm in time).

ANSI escape sequences are stripped for display; the underlying
commands and their output are unchanged.
"""

from __future__ import annotations

import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b\([A-Z]")


def main() -> int:
    root = tk.Tk()
    root.title("BuildDoctor demo")
    root.geometry("1280x720+0+0")
    text = tk.Text(root, bg="black", fg="white",
                   font=("DejaVu Sans Mono", 14),
                   wrap="word", insertbackground="white")
    text.pack(fill="both", expand=True)

    proc = subprocess.Popen(
        ["bash", str(ROOT / "demo" / "demo.sh")],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1,
        env=os.environ,  # inherit proxy + API key
    )
    lines: queue.Queue[str | None] = queue.Queue()

    def pump() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.put(ANSI_RE.sub("", line))
        proc.wait()
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()

    def drain() -> None:
        done = False
        while True:
            try:
                item = lines.get_nowait()
            except queue.Empty:
                break
            if item is None:
                done = True
                break
            text.insert("end", item)
            text.see("end")
        if done:
            root.after(1500, root.destroy)
        else:
            root.after(100, drain)

    root.after(100, drain)
    root.mainloop()
    return proc.returncode or 0


if __name__ == "__main__":
    raise SystemExit(main())
