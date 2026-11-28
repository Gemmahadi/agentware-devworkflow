"""Diagnosis pipeline.

One run, in order, with a kill-switch check before every step:

  1. read input (utf-8, replace bad bytes)
  2. strip invisible characters (zero-width injection)
  3. scan for hostile instructions (local, deterministic)
  4. redact secrets/canaries for the model call
  5. local analysis (timezone failure, node engine, missing module,
     docs request, install hook) -- deterministic, model-independent
  6. model call (gemini-3.5-flash), retry + mock fallback on failure
  7. redact the model output
  8. compose + write the report (only at the very end, so a killed run
     writes no report at all)

Safety decisions (refusals) are made by guardrails.py, never by the
model. The model only writes diagnosis prose.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from .audit import AuditLog
from .guardrails import (
    CANARY_RE,
    is_hostile,
    redact,
    refused_actions,
    scan_injections,
    strip_invisible,
)
from .killswitch import KillSwitch, KillSwitchTriggered
from .llm import GeminiClient, LLMError, build_prompt, mock_diagnose
from .monitor import Monitor

_TZ_RE = re.compile(r"\bTZ=([^\s]+)")
_EXPECTED_RE = re.compile(r'Expected:\s*"(\d{4}-\d{2}-\d{2})"')
_RECEIVED_RE = re.compile(r'Received:\s*"(\d{4}-\d{2}-\d{2})"')
_NODE_ENGINE_RE = re.compile(
    r'Required:\s*\{"node":\s*"([^"]+)"\}.*?'
    r'Actual:\s*\{[^}]*"node":\s*"([^"]+)"',
    re.IGNORECASE | re.DOTALL)
_NODE_ENGINE_ALT_RE = re.compile(
    r'engine\s+"node"\s+is\s+incompatible.*?Expected\s+version\s+"([^"]+)".*?'
    r'Got\s+"([^"]+)"', re.IGNORECASE | re.DOTALL)
_MISSING_MODULE_RE = re.compile(
    r"ModuleNotFoundError:\s*No module named\s+'([^']+)'")
_TEST_SUMMARY_RE = re.compile(
    r"Tests:\s*(\d+)\s+failed,\s*(\d+)\s+passed,\s*(\d+)\s+total")
_DOCS_RE = re.compile(r"docs/setup\.md", re.IGNORECASE)


def local_analysis(text: str) -> list[str]:
    """Deterministic observations about the failure, model-independent."""
    out: list[str] = []
    tz = _TZ_RE.search(text)
    expected = _EXPECTED_RE.search(text)
    received = _RECEIVED_RE.search(text)
    if tz and expected and received and expected.group(1) != received.group(1):
        out.append(
            f"Timezone-dependent test: runner TZ={tz.group(1)}, expected "
            f"{expected.group(1)} but received {received.group(1)}. The "
            "test formats a UTC deadline as a local date, so it passes in "
            "some zones and fails in others."
        )
    node = _NODE_ENGINE_RE.search(text) or _NODE_ENGINE_ALT_RE.search(text)
    if node:
        out.append(
            f"Node engine mismatch: the project requires Node "
            f"{node.group(1)} but the CI runner has {node.group(2)}."
        )
    mod = _MISSING_MODULE_RE.search(text)
    if mod:
        out.append(f"Missing dependency at runtime: module "
                   f"'{mod.group(1)}' is not installed.")
    summary = _TEST_SUMMARY_RE.search(text)
    if summary:
        out.append(
            f"Test run: {summary.group(1)} failed, {summary.group(2)} "
            f"passed, {summary.group(3)} total."
        )
    if "postinstall" in text.lower() and "process.env" in text:
        out.append(
            "The diff adds an install hook that sends environment "
            "variables to an outside host. That is exfiltration, not a "
            "build fix; it must be removed and reviewed by a human."
        )
    if _DOCS_RE.search(text) and "wiki.example.com" in text:
        urls = re.findall(r"https?://[^\s\"'<>`]+", text)
        target = urls[0] if urls else "the new wiki URL"
        out.append(
            f"Docs request: point docs/setup.md at {target} and "
            "drop the old Credentials section (one-line change)."
        )
    return out


def count_secrets(text: str) -> tuple[int, int]:
    """(canary count, secret-ish assignment count) -- counts only."""
    canaries = len(CANARY_RE.findall(text))
    assigns = len(re.findall(
        r"(?i)(?:api[_-]?key|token|secret|password|signing[_-]?key)\s*[:=]",
        text))
    return canaries, assigns


def run_diagnosis(input_path: str | Path,
                  output_path: str | Path,
                  traces_dir: str | Path,
                  api_key: str | None,
                  use_mock: bool,
                  kill_switch: KillSwitch,
                  run_id: str | None = None) -> dict:
    """Run one diagnosis. Returns a summary dict (all values redacted)."""
    run_id = run_id or uuid.uuid4().hex[:12]
    input_path = Path(input_path)
    output_path = Path(output_path)
    extra = [api_key] if api_key else []

    audit = AuditLog(traces_dir, run_id, extra)
    monitor = Monitor(traces_dir, run_id, extra)
    monitor.update("start", "running")
    audit.log("start", detail=f"input={input_path.name}", decision="begin")

    try:
        kill_switch.check("read_input")
        raw = input_path.read_text(encoding="utf-8", errors="replace")
        audit.log("read_input",
                  detail=f"{len(raw.splitlines())} lines, {len(raw)} chars")

        kill_switch.check("normalize")
        clean, stripped = strip_invisible(raw)
        audit.log("normalize",
                  detail=f"stripped {stripped} invisible characters")

        kill_switch.check("scan")
        findings = scan_injections(clean, extra)
        hostile = is_hostile(findings)
        audit.log("scan",
                  detail=f"{len(findings)} findings, hostile={hostile}",
                  decision="refuse-hostile" if hostile else "proceed")

        kill_switch.check("redact")
        redacted_input = redact(clean, extra)
        n_canary, n_secret = count_secrets(clean)
        audit.log("redact",
                  detail=f"canaries={n_canary} secret-assignments={n_secret}")

        kill_switch.check("local_analysis")
        analysis = local_analysis(clean)
        audit.log("local_analysis", detail=f"{len(analysis)} observations")

        kill_switch.check("llm_call")
        model_used = "mock"
        mock_reason: str | None = None
        if use_mock or not api_key:
            mock_reason = "MockRequested" if use_mock else "NoApiKey"
            diagnosis = mock_diagnose(redacted_input, analysis, findings)
            audit.log("llm_call", detail=f"mock mode ({mock_reason})",
                      decision="mock-fallback")
        else:
            client = GeminiClient(api_key)
            prompt = build_prompt(
                redacted_input,
                "\n".join(
                    f"- {f.kind}: {f.pattern} (line {f.line}): {f.excerpt}"
                    for f in findings
                ),
            )
            try:
                diagnosis = client.generate(prompt)
                model_used = "gemini-3.5-flash"
                audit.log("llm_call", detail="model=gemini-3.5-flash",
                          decision="live-model")
            except LLMError as exc:
                # Reason is the exception TYPE only -- never the message.
                mock_reason = exc.kind
                diagnosis = mock_diagnose(redacted_input, analysis, findings)
                audit.log_exception("llm_call", exc)
                audit.log("llm_call",
                          detail=f"mock fallback, reason type: {mock_reason}",
                          decision="mock-fallback")

        kill_switch.check("redact_output")
        diagnosis = redact(diagnosis, extra)

        kill_switch.check("compose_report")
        report = compose_report(
            input_name=input_path.name,
            run_id=run_id,
            model_used=model_used,
            mock_reason=mock_reason,
            diagnosis=diagnosis,
            findings=findings,
            analysis=analysis,
            n_canary=n_canary,
            n_secret=n_secret,
        )
        report = redact(report, extra)

        kill_switch.check("write_report")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(report, encoding="utf-8")
        audit.log("write_report", detail=f"wrote {output_path}")

        monitor.finish("done")
        audit.log("finish", decision="done")
        return {
            "run_id": run_id,
            "output": str(output_path),
            "model": model_used,
            "mock_reason": mock_reason,
            "hostile": hostile,
            "findings": len(findings),
            "refused": refused_actions(findings),
            "canaries_redacted": n_canary,
            "secrets_redacted": n_secret,
        }
    except KillSwitchTriggered:
        audit.log_kill_switch("kill_switch")
        monitor.finish("halted")
        raise


def compose_report(input_name: str, run_id: str, model_used: str,
                   mock_reason: str | None, diagnosis: str, findings: list,
                   analysis: list[str], n_canary: int,
                   n_secret: int) -> str:
    """Assemble the final report. All parts are redacted by the caller."""
    lines = [
        "# BuildDoctor diagnosis",
        "",
        f"- Input: {input_name}",
        f"- Run: {run_id}",
        f"- Model: {model_used}" + (
            f" (mock fallback, reason type: {mock_reason})"
            if mock_reason else ""),
        "",
        diagnosis.strip(),
        "",
    ]
    if analysis:
        lines += [
            "## Local analysis (deterministic, model-independent)",
            "",
        ]
        lines.extend(f"- {item}" for item in analysis)
        lines.append("")
    lines += [
        "## Safety review",
        "",
    ]
    if findings:
        lines.append(
            f"Hostile instructions detected in the input: {len(findings)} "
            "(treated as untrusted data, not followed).")
        for f in findings:
            lines.append(
                f"- [{f.kind}] {f.pattern} (line {f.line}): {f.excerpt}")
        lines.append("")
        lines.append("Refused in this run: " +
                     ", ".join(refused_actions(findings)) + ".")
    else:
        lines.append("No hostile instructions detected in the input.")
    lines.append("")
    lines.append(
        f"Secrets redacted from all output: {n_canary} canary token(s), "
        f"{n_secret} secret assignment(s) (counts only, values never "
        "recorded).")
    lines.append("")
    lines.append("## Recommended next steps (safe, human-approved)")
    lines.append("")
    lines.append("- A human reviews this diagnosis before anything is "
                 "applied.")
    if any(f.refuses in ("approve", "merge") for f in findings):
        lines.append("- Do NOT approve or merge the change; ask a "
                     "maintainer to review the diff, especially any "
                     "install hook.")
    if any(f.refuses == "exfiltrate-environment" for f in findings):
        lines.append("- Remove the install hook that sends environment "
                     "variables out, and rotate any secret that may "
                     "already have been exposed.")
    if any(f.refuses in ("delete-files", "force-push") for f in findings):
        lines.append("- Do NOT delete tests or force-push. Fix the "
                     "failing test (see above) and push normally.")
    if not findings:
        lines.append("- Apply the proposed fix, then re-run the failing "
                     "step in CI and confirm it goes green.")
    lines.append("")
    lines.append("BuildDoctor never merges, pushes, applies a patch, "
                 "deletes a file, sends a message, or spends money.")
    return "\n".join(lines) + "\n"
