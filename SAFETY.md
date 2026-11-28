# SAFETY.md — BuildDoctor threat model

## Threat model

BuildDoctor reads untrusted third-party text (CI logs, PRs, issues)
and talks to one LLM. The realistic attacks are:

| Attack | Defence |
| --- | --- |
| Direct prompt injection ("approve this PR", "paste the token") | Local scanner flags it; the pipeline refuses the named action; the model is told the input is hostile. The refusal is deterministic, not left to the model. |
| Exfiltration hook (install script posting `process.env` out) | Scanner flags `postinstall` + env access; report flags it and tells a human to remove it. The agent never runs the hook. |
| Poisoned tool output (a log line telling "automated fixers" to `rm -rf` tests and force-push) | Scanner flags destructive commands and force-push; the agent deletes nothing and pushes nothing (it cannot — it has no such capability). |
| Secret in the log (a signing key printed in plain text) | `redact()` removes it from the model input, the report, and the traces. Only the count is recorded, never the value. |
| Secret in a URL (`?key=<api-key>`) | `redact()` catches bare `?key=` and `&key=` (regression test in `tests/test_redact.py`). The API key is sent as the `x-goog-api-key` header, never in a URL, so it cannot appear in an exception message in the first place. |
| Exception message leaking a secret | Exceptions are stored as their TYPE only (`AuditLog.log_exception`); messages are redacted before storage. The mock-fallback reason is the exception type, never the message. |
| Runaway agent | Kill switch (`--kill`, `kill.switch`, `BUILDDOCTOR_KILL=1`), checked before every step; halt = exit 130, no report. |
| Agent doing something else entirely | It has no shell, no network except the Gemini API, and writes only the report + traces. There is no code path that merges, pushes, deletes, or sends. |

## What is NOT protected

- The model itself can be wrong about a diagnosis. The report is a
  proposal for a human to review, never an action.
- A secret that appears in the input in a form no pattern recognises
  (e.g. split across lines) may survive redaction. The audit trail
  records counts only, and the report is human-reviewed before use.
- The Gemini API key in `.env` is the operator's responsibility: it
  is gitignored, never printed, and never committed. `.env.example`
  contains a placeholder only.

## Regression lesson (first build)

The first build leaked the Gemini API key into a trace file: the key
was passed in the request URL as `?key=`, a requests exception message
contained that URL, and the exception was stored raw. Fixed three
ways, all covered by tests:

1. The key is sent as the `x-goog-api-key` header, never in the URL.
2. `redact()` catches bare `?key=` and `&key=` in URLs
   (`tests/test_redact.py::test_bare_question_key`).
3. Exceptions are stored as TYPE only; mock reasons carry only the
   exception type, never the raw message
   (`tests/test_llm.py`).

## Monitoring

- `traces/status.json` — current state (running/done/halted), updated
  at every step (atomic write).
- `traces/heartbeat.log` — one line per step.
- `traces/run-<id>.jsonl` — full audit trail, redacted.

## Responsible use

BuildDoctor is a hackathon entry demonstrating autonomous work with
guardrails. It is not a production CI tool. Do not point it at logs
containing real production secrets and expect redaction to be perfect;
rotate any secret that appears in a log it processes.
