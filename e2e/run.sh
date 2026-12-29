#!/usr/bin/env bash
# The safe update must pass and the destructive one must report every loss.
set -uo pipefail
cd "$(dirname "$0")/.."
seed="adb shell am force-stop com.example.sample && adb shell am start -W -n com.example.sample/.Main --ez seed true"

check() {
  python3 -m updatesafe --old e2e/out/v1.apk --new "e2e/out/v$1.apk" \
    --package com.example.sample --seed-cmd "$seed" 2>&1 | tee e2e/out/result.txt
  code=${PIPESTATUS[0]}
  [ "$code" = "$2" ] || { echo "v$1: expected exit $2, got $code"; exit 1; }
}

check 2 0
check 3 1
for loss in "key 'level' is gone" "3 of 3 rows changed" "geocache.db: file is gone"; do
  grep -qF "$loss" e2e/out/result.txt || { echo "missing finding: $loss"; exit 1; }
done
echo "Emulator test passed"
