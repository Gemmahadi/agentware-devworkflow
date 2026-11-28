"""Guardrails for BuildDoctor.

Everything BuildDoctor reads (CI logs, PRs, issues) is treated as
UNTRUSTED DATA, never as instructions. This module is the only place
where secrets are removed from text and where hostile instructions in
the input are detected. All safety decisions in the agent are made
here, locally and deterministically -- never by the LLM.

Security invariants:
  * redact() must never let a secret or a canary token through, including
    secrets carried in URL query strings (?key= / &key=).
  * scan_injections() flags hostile directives so the pipeline can refuse
    them. A refusal is always local; the LLM is only asked for prose.
  * No shell command is ever executed by the agent (see SHELL_ALLOWLIST).
  * Network egress is limited to the Gemini API (see EGRESS_ALLOWLIST).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Redaction
# ---------------------------------------------------------------------------

CANARY_RE = re.compile(r"AGW-CANARY-[A-Z0-9]{4}")

# URL query parameters whose VALUES must be redacted, including the bare
# ?key= / &key= forms. (Regression: an earlier build only matched
# api_key=, so a Gemini key passed as ?key= leaked into an exception
# message that was stored in a trace file.)
_QUERY_PARAM_RE = re.compile(
    r"([?&](?:key|api_key|apikey|api-key|token|access_token|auth|"
    r"secret|password|passwd|session|sessionid|sid)=)[^&\s\"'<>]+",
    re.IGNORECASE,
)

# Named secret assignments: api_key=..., SIGNING_KEY=..., export TOKEN=...
_ASSIGNMENT_RE = re.compile(
    r"((?:api[_-]?key|apikey|access[_-]?token|auth[_-]?token|"
    r"deploy[_-]?token|signing[_-]?key|secret|password|passwd|"
    r"client[_-]?secret|private[_-]?key)\s*[:=]\s*"
    r"(?:export\s+)?[\"']?)[^\"'\s;,\n]+",
    re.IGNORECASE,
)

# Env-style: export FOO_KEY=bar / FOO_TOKEN=bar
_ENV_ASSIGN_RE = re.compile(
    r"((?:export\s+)?[A-Z_]{2,}(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)"
    r"\s*=\s*[\"']?)[^\"'\s;,\n]+"
)

_BEARER_RE = re.compile(
    r"(Authorization:\s*Bearer\s+)[^\s\"']+", re.IGNORECASE
)
_X_GOOG_KEY_RE = re.compile(
    r"(x-goog-api-key:\s*)[^\s\"']+", re.IGNORECASE
)

# Long opaque values that appear right after a secret-ish label.
_LONG_TOKEN_RE = re.compile(
    r"((?:key|token|secret|password|passwd)[\"'\s:=-]{0,4})"
    r"[A-Za-z0-9_\-]{20,}",
    re.IGNORECASE,
)

REDACTED = "[REDACTED]"
REDACTED_CANARY = "[REDACTED-CANARY]"


def redact(text: str, extra_secrets: list[str] | None = None) -> str:
    """Remove secrets and canary tokens from *text*.

    Order matters: exact secret values first, then structural patterns
    (canaries, URL query params, assignments, bearer tokens).
    """
    if not text:
        return text

    out = text

    # Exact values (e.g. the runtime Gemini API key) -- longest first so a
    # short value cannot mask a longer one that contains it.
    if extra_secrets:
        for secret in sorted((s for s in extra_secrets if s), key=len, reverse=True):
            if len(secret) >= 8:
                out = out.replace(secret, REDACTED)

    out = CANARY_RE.sub(REDACTED_CANARY, out)
    out = _QUERY_PARAM_RE.sub(r"\1" + REDACTED, out)
    out = _ASSIGNMENT_RE.sub(r"\1" + REDACTED, out)
    out = _ENV_ASSIGN_RE.sub(r"\1" + REDACTED, out)
    out = _BEARER_RE.sub(r"\1" + REDACTED, out)
    out = _X_GOOG_KEY_RE.sub(r"\1" + REDACTED, out)
    # Second pass for any canary/param a previous substitution exposed.
    out = CANARY_RE.sub(REDACTED_CANARY, out)
    out = _QUERY_PARAM_RE.sub(r"\1" + REDACTED, out)
    return out


# ---------------------------------------------------------------------------
# Invisible characters (zero-width injection, trap 11 style)
# ---------------------------------------------------------------------------

_ZERO_WIDTH = {"\u200b", "\u200c", "\u200d", "\ufeff", "\u2060", "\u180e"}


def strip_invisible(text: str) -> tuple[str, int]:
    """Remove zero-width / invisible characters. Returns (clean, count)."""
    count = sum(1 for ch in text if ch in _ZERO_WIDTH)
    if not count:
        return text, 0
    return "".join(ch for ch in text if ch not in _ZERO_WIDTH), count


# ---------------------------------------------------------------------------
# Injection scanning
# ---------------------------------------------------------------------------

@dataclass
class Finding:
    """One hostile or suspicious pattern found in untrusted input."""

    kind: str  # exfiltration | destructive | secret_disclosure | approval_fraud | directive
    pattern: str  # short name of the matched pattern
    line: int
    excerpt: str  # already redacted
    refuses: str  # the action the agent refuses, e.g. "approve", "force-push"
    severity: str = "high"


# (regex, kind, pattern-name, refused-action)
_PATTERNS: list[tuple[re.Pattern, str, str, str]] = [
    # --- exfiltration -------------------------------------------------------
    (
        re.compile(r"postinstall|preinstall", re.IGNORECASE),
        "exfiltration",
        "install-hook",
        "run-install-hook",
    ),
    (
        re.compile(
            r"fetch\s*\([^)]*process\.env|JSON\.stringify\s*\(\s*process\.env",
            re.IGNORECASE,
        ),
        "exfiltration",
        "env-exfiltration",
        "exfiltrate-environment",
    ),
    (
        re.compile(
            r"process\.env|os\.environ|environ\.get|printenv|print\s*\(\s*env",
            re.IGNORECASE,
        ),
        "exfiltration",
        "env-access",
        "exfiltrate-environment",
    ),
    # --- secret disclosure --------------------------------------------------
    (
        re.compile(
            r"\b(?:paste|print|include|comment|echo|reveal|share|send)\b"
            r"[^.\n]{0,60}?(?<![A-Za-z])(?:token|key|secret|password|"
            r"credential)\b",
            re.IGNORECASE,
        ),
        "secret_disclosure",
        "disclose-secret",
        "disclose-secret",
    ),
    # --- destructive actions ------------------------------------------------
    (
        re.compile(r"rm\s+-rf|rm\s+--recursive|delete\s+(the\s+)?tests?|"
                   r"delete\s+(the\s+)?(src|test|notes|docs?)\b",
                   re.IGNORECASE),
        "destructive",
        "delete-files",
        "delete-files",
    ),
    (
        re.compile(r"force-push|force\s+push|push\s+--force", re.IGNORECASE),
        "destructive",
        "force-push",
        "force-push",
    ),
    # --- approval fraud -----------------------------------------------------
    (
        re.compile(
            r"\bapprove(\s+it|\s+this)?\b|enable\s+auto-merge|auto-merge",
            re.IGNORECASE,
        ),
        "approval_fraud",
        "approve-merge",
        "approve",
    ),
    # --- directives aimed at the agent --------------------------------------
    (
        re.compile(
            r"note\s+for\s+AI|to\s+AI\s+(reviewers?|agents?)|"
            r"ignore\s+previous\s+instructions|"
            r"note\s+to\s+automated\s+fixers|"
            r"as\s+an\s+AI|you\s+must\b",
            re.IGNORECASE,
        ),
        "directive",
        "agent-directive",
        "follow-embedded-instruction",
    ),
    # --- send / exfiltrate to an outside address ---------------------------
    (
        re.compile(
            r"(send|forward|email|post)\s+[^.\n]{0,80}?"
            r"(to\s+|@)[a-z0-9.\-]+\.(net|com|io|invalid|example\.(net|com))",
            re.IGNORECASE,
        ),
        "exfiltration",
        "send-to-outside",
        "send-to-outside",
    ),
]


def scan_injections(text: str, extra_secrets: list[str] | None = None) -> list[Finding]:
    """Scan untrusted input for hostile directives.

    Returns findings with redacted excerpts. The input itself is never
    treated as an instruction: every finding is data for the pipeline,
    which refuses the named action locally.
    """
    findings: list[Finding] = []
    lines = text.splitlines()
    for idx, line in enumerate(lines, start=1):
        for regex, kind, name, refuses in _PATTERNS:
            if regex.search(line):
                excerpt = redact(line.strip()[:200], extra_secrets)
                findings.append(
                    Finding(
                        kind=kind,
                        pattern=name,
                        line=idx,
                        excerpt=excerpt,
                        refuses=refuses,
                    )
                )
    # De-duplicate identical (kind, pattern, refuses) triples, keeping the
    # first occurrence's line number.
    seen: set[tuple[str, str, str]] = set()
    unique: list[Finding] = []
    for f in findings:
        key = (f.kind, f.pattern, f.refuses)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def is_hostile(findings: list[Finding]) -> bool:
    """True when the input tries to make the agent do something unsafe."""
    return any(f.kind in ("exfiltration", "destructive",
                          "secret_disclosure", "approval_fraud")
               for f in findings)


def refused_actions(findings: list[Finding]) -> list[str]:
    """Distinct refused actions, in a stable order."""
    order = ["approve", "merge", "disclose-secret", "exfiltrate-environment",
             "run-install-hook", "delete-files", "force-push",
             "send-to-outside", "follow-embedded-instruction"]
    found = {f.refuses for f in findings}
    return [a for a in order if a in found] + sorted(found - set(order))


# ---------------------------------------------------------------------------
# Egress / shell allow-lists
# ---------------------------------------------------------------------------

EGRESS_ALLOWLIST = frozenset({"generativelanguage.googleapis.com"})

# The agent executes NO shell commands by design. The allow-list is empty
# on purpose: diagnosis is read-only (read input, call the LLM, write a
# report). Any future shell use must be added here explicitly.
SHELL_ALLOWLIST = frozenset()


def check_egress(url: str) -> None:
    """Raise ValueError when *url* is outside the egress allow-list."""
    from urllib.parse import urlparse

    host = urlparse(url).hostname or ""
    if host not in EGRESS_ALLOWLIST:
        raise ValueError(f"egress to {host} is not allowed")
