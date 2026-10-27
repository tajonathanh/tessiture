#!/usr/bin/env sh
# Live checks after a deploy (black box, ~70 requests to /api/status, nothing stored: no cookie is sent).
# Usage: scripts/probe_live.sh https://tessiture-khns.onrender.com
set -u
U="${1:?base url}"

echo "== headers"
curl -s -D - -o /dev/null "$U/api/status" | tr -d '\r' \
  | grep -iE "^(strict-transport-security|content-security-policy|x-content-type-options|x-frame-options|referrer-policy):"

echo "== rate limit: 62 calls with one client; expect 429 after 60"
codes=""
for i in $(seq 1 62); do codes="$codes $(curl -s -o /dev/null -w '%{http_code}' "$U/api/status")"; done
echo "$codes" | tr ' ' '\n' | sort | uniq -c

echo "== spoofing: the same client with forged headers must stay limited (expect 429)"
for h in "X-Forwarded-For: 203.0.113.50" "CF-Connecting-IP: 203.0.113.51"; do
  printf '%s -> ' "$h"; curl -s -o /dev/null -w '%{http_code}\n' -H "$h" "$U/api/status"
done
