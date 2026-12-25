#!/usr/bin/env bash
# Round F quality gate runner: sequential to keep timings honest, one log per gate.
set -u
ROOT="C:/dev/SOFRA"
OUT="$ROOT/EVIDENCE/2026-11-22-round-f"
cd "$ROOT" || exit 1

run() {
  name="$1"; shift
  dir="$1"; shift
  ( cd "$dir" && "$@" ) > "$OUT/$name.log" 2>&1
  echo "$name=$?" >> "$OUT/gates.exit"
}

: > "$OUT/gates.exit"

run ollama-integration "$ROOT/backend" env PYTHONIOENCODING=utf-8 SOFRA_OLLAMA_MODEL=qwen2.5:3b-instruct-q4_K_M python -m pytest tests/test_ollama_assistant_integration.py -q -p no:cacheprovider
run rounde-regression "$ROOT/backend" env PYTHONIOENCODING=utf-8 python -m pytest tests/test_assistant_expanded_evaluation.py tests/test_assistant_conversation_quality.py tests/test_assistant_nlu.py tests/test_assistant_runtime.py -q -p no:cacheprovider
run card-e2e "$ROOT" env PYTHONIOENCODING=utf-8 python backend/scripts/run_e2e_isolated.py -- tests/e2e/cart-undo.spec.ts
run tsc "$ROOT" npx tsc --noEmit
run lint "$ROOT" npm run lint
run unit "$ROOT" npm run test:unit
run build "$ROOT" npm run build
run flutter-analyze "$ROOT/mobile" flutter analyze
run flutter-test "$ROOT/mobile" flutter test
run semgrep "$ROOT" semgrep --config "$ROOT/.semgrep.yml" --error --quiet backend/app frontend/src 2>/dev/null
echo "ALL_GATES_DONE" >> "$OUT/gates.exit"
