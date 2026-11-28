# Demo video

`builddoctor-demo.mp4` (1280x720, ≤3 min) shows:

1. One full unsupervised run: `python3 -m builddoctor diagnose
   --input examples/ci-failure.txt` with the live model
   (gemini-3.5-flash) — trigger to diagnosis, plus the
   `traces/status.json` and `traces/heartbeat.log` live monitoring.
2. The kill-switch demo: the same command with `BUILDDOCTOR_KILL=1`
   halts with exit 130, writes no report, and the audit trail records
   `halted_by_kill_switch`.

Recorded with `demo/record.py` (Xvfb + tkinter terminal + ffmpeg
x11grab). Every subprocess inherits the environment explicitly, so the
egress proxy and the API key survive into the demo terminal.

The video itself is gitignored (`*.mp4`); the traces it produced are
committed under `traces/` (run id `demo` / `demo-kill`).
