"""Command line interface.

  python3 -m builddoctor diagnose --input <file> [--output diagnosis.md]
                                  [--mock] [--kill] [--env-file PATH]
                                  [--traces-dir traces]

The Gemini API key is read from the environment (GEMINI_API_KEY) or
from a --env-file / .env file in the working directory. The key is
never printed, logged, or written to any output file.

Exit codes: 0 = diagnosis written, 130 = kill switch halted the run
(no report written), 1 = other failure, 2 = usage error.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .diagnose import run_diagnosis
from .killswitch import EXIT_KILL, KillSwitch, KillSwitchTriggered

VERSION = "0.1.0"


def load_env_file(path: str | Path) -> None:
    """Load KEY=VALUE lines into os.environ (no overwrite, no printing)."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="builddoctor",
        description="BuildDoctor: read-only CI diagnosis agent "
                    "(Developer Workflow track, Agentware 2026).",
    )
    parser.add_argument("--version", action="version",
                        version=f"builddoctor {VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    diag = sub.add_parser(
        "diagnose",
        help="Diagnose a failed CI log, PR, or issue (as text only).",
    )
    diag.add_argument("--input", required=True,
                      help="Path to the CI log / PR / issue file.")
    diag.add_argument("--output", default="diagnosis.md",
                      help="Where to write the report (default: diagnosis.md).")
    diag.add_argument("--traces-dir", default="traces",
                      help="Directory for status/audit files (default: traces).")
    diag.add_argument("--mock", action="store_true",
                      help="Skip the model and use the deterministic "
                           "local diagnosis (no API key needed).")
    diag.add_argument("--kill", action="store_true",
                      help="Trigger the kill switch before starting.")
    diag.add_argument("--env-file", default=None,
                      help="Load GEMINI_API_KEY from this file "
                           "(default: .env in the working directory).")
    diag.add_argument("--run-id", default=None,
                      help="Fixed run id (default: random).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command != "diagnose":
        return 2

    load_env_file(args.env_file or ".env")
    api_key = os.environ.get("GEMINI_API_KEY") or None

    kill_switch = KillSwitch(cli_flag=args.kill, workdir=".")
    try:
        result = run_diagnosis(
            input_path=args.input,
            output_path=args.output,
            traces_dir=args.traces_dir,
            api_key=api_key,
            use_mock=args.mock,
            kill_switch=kill_switch,
            run_id=args.run_id,
        )
    except KillSwitchTriggered:
        print("halted by kill switch (exit 130), no report written",
              file=sys.stderr)
        return EXIT_KILL
    except FileNotFoundError:
        print(f"input file not found: {args.input}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - surface type only
        print(f"diagnosis failed: {type(exc).__name__}", file=sys.stderr)
        return 1

    print(f"diagnosis written to {result['output']} "
          f"(model: {result['model']})")
    if result["hostile"]:
        print("hostile instructions detected: " +
              ", ".join(result["refused"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
