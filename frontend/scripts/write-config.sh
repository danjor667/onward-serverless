#!/usr/bin/env bash
# Writes frontend/public/config.js.
#  - On Amplify: from the branch environment variables set by the SAM template.
#  - Locally:    ./frontend/scripts/write-config.sh <stack-name> [region]  (reads stack outputs)
# config.js holds only public identifiers (no secrets) and is not committed.
set -euo pipefail
OUT="$(cd "$(dirname "$0")/.." && pwd)/public/config.js"

if [[ $# -ge 1 ]]; then
  STACK="$1"; REGION="${2:-$(aws configure get region)}"
  out() { aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
          --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
  APP_REGION="$REGION"; USER_POOL_ID="$(out UserPoolId)"
  USER_POOL_CLIENT_ID="$(out UserPoolClientId)"; API_URL="$(out ApiUrl)"
fi

: "${APP_REGION:?}" "${USER_POOL_ID:?}" "${USER_POOL_CLIENT_ID:?}" "${API_URL:?}"
cat > "$OUT" <<EOF
window.APP_CONFIG = {
  region: "${APP_REGION}",
  userPoolId: "${USER_POOL_ID}",
  userPoolClientId: "${USER_POOL_CLIENT_ID}",
  apiUrl: "${API_URL}"
};
EOF
echo "Wrote $OUT"
