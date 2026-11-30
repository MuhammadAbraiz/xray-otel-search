#!/usr/bin/env bash
# Start a fresh emulator, run the comparison, stop everything. Usage: EMULATOR_ENV=... ./run.sh RUN_NAME
set -euo pipefail
cd "$(dirname "$0")"
out="$PWD/results/raw/${1:?run name}"; [ -e "$out" ] && { echo "run exists"; exit 2; }
source "${EMULATOR_ENV:?}"
ss -ltn | grep -q "127.0.0.1:$EMU_PORT " && { echo "emulator port in use"; exit 2; }
mkdir -p "$out"
sha256sum run.sh lab/compare.py lab/*.yaml requirements.txt > "$out/code-hashes.txt"
{ .venv/bin/python --version; .venv/bin/pip freeze; env -i HOME="$out" vendor/otelcol-0.166.0/otelcol-contrib --version; } > "$out/versions.txt"
HOME="$EMU_HOME" "$EMU_BIN" >"$out/emulator.log" 2>&1 & pid=$!
trap 'kill $pid 2>/dev/null; wait $pid 2>/dev/null || true' EXIT
for _ in $(seq 60); do
  [ -f "$EMU_FILES/ca.pem" ] && curl -sf --cacert "$EMU_FILES/ca.pem" "$AWS_ENDPOINT_URL/__admin/health" >/dev/null && break
  sleep 1
done
export AWS_CA_BUNDLE="$EMU_FILES/ca.pem"
.venv/bin/python lab/compare.py "$out" 2>&1 | tee "$out/output.txt"
