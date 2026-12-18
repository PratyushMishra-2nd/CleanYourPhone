#!/usr/bin/env bash
# Connect to an already-paired phone over Wireless debugging and print its serial.
# First time only: adb pair <IP:PORT> <CODE>   (Developer options > Wireless debugging > Pair with code)
# The connect port changes every time Wireless debugging is toggled, so we find it over mDNS.
set -euo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows: stop rewriting /data/... phone paths

existing=$(adb devices | awk 'NR>1 && $2=="device" && $1 ~ /:[0-9]+$/ {print $1; exit}')
if [ -n "${existing:-}" ]; then echo "$existing"; exit 0; fi

for _ in 1 2 3 4 5; do
  addr=$(adb mdns services 2>/dev/null | awk '/_adb-tls-connect/ {print $3; exit}')
  if [ -n "${addr:-}" ]; then
    adb connect "$addr" >/dev/null 2>&1 || true
    sleep 2
    if [ "$(adb -s "$addr" get-state 2>/dev/null)" = "device" ]; then echo "$addr"; exit 0; fi
  fi
  sleep 3
done

cat >&2 <<'EOF'
No phone found.
- Developer options > Wireless debugging must be ON (it turns off when the screen locks on many phones).
- Phone and computer on the same Wi-Fi.
- Never paired? Run: adb pair <IP:PORT> <CODE>  using "Pair device with pairing code".
- Or plug in USB with USB debugging on.
EOF
exit 1
