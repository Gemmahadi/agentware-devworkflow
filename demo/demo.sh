#!/bin/bash
# BuildDoctor demo — runs inside xterm under Xvfb, recorded by ffmpeg.
# Do NOT clear the environment: the egress proxy variables and the
# Gemini API key come from the inherited environment. (The first
# build's demo wiped the environment and lost the proxy, which broke
# the live model call.)
set -a
# shellcheck disable=SC1091
source ~/workspace/prize-runs/zyrelyx/.env
set +a
cd ~/workspace/prize-runs/agentware-2026 || exit 1
echo "=== BuildDoctor - Agentware 2026, Developer Workflow track ==="
echo
echo "--- 1. One full unsupervised run (live model, gemini-3.5-flash) ---"
sleep 2
PYTHONPATH=src python3 -m builddoctor diagnose --input examples/ci-failure.txt --run-id demo
echo "exit: $?"
sleep 3
echo
echo "--- 2. The diagnosis ---"
sleep 1
head -32 diagnosis.md
sleep 7
echo
echo "--- 3. Live monitoring ---"
sleep 1
cat traces/status.json
tail -3 traces/heartbeat.log
sleep 5
echo
echo "--- 4. Kill switch demo ---"
sleep 1
BUILDDOCTOR_KILL=1 PYTHONPATH=src python3 -m builddoctor diagnose \
  --input examples/ci-failure.txt --output diagnosis-killed.md \
  --run-id demo-kill
echo "exit: $?"
ls diagnosis-killed.md 2>&1
sleep 3
echo
echo "--- 5. The audit trail shows the halt ---"
grep halted_by_kill_switch traces/run-demo-kill.jsonl
sleep 4
echo
echo "=== Done. BuildDoctor: diagnosis as text, never an action. ==="
sleep 3
touch ~/workspace/prize-runs/agentware-2026/demo/.demo-done
