#!/usr/bin/env bash
set -euo pipefail

KEYCHAIN_APP_ID_SERVICE="${LARK_MCP_APP_ID_SERVICE:-codex-feishu-mcp-app-id}"
KEYCHAIN_APP_SECRET_SERVICE="${LARK_MCP_APP_SECRET_SERVICE:-codex-feishu-mcp-app-secret}"
DOMAIN="${LARK_OPENAPI_DOMAIN:-https://open.feishu.cn}"
TOKEN_MODE="${LARK_TOKEN_MODE:-auto}"

read_keychain_secret() {
  local service="$1"
  security find-generic-password -a "${USER}" -s "${service}" -w 2>/dev/null || true
}

APP_ID="${FEISHU_APP_ID:-${LARK_APP_ID:-$(read_keychain_secret "${KEYCHAIN_APP_ID_SERVICE}")}}"
APP_SECRET="${FEISHU_APP_SECRET:-${LARK_APP_SECRET:-$(read_keychain_secret "${KEYCHAIN_APP_SECRET_SERVICE}")}}"

if [[ -z "${APP_ID}" || -z "${APP_SECRET}" ]]; then
  cat >&2 <<'EOF'
Missing Feishu credentials.
Set FEISHU_APP_ID / FEISHU_APP_SECRET, or store them in macOS Keychain first.
Expected services:
  codex-feishu-mcp-app-id
  codex-feishu-mcp-app-secret
EOF
  exit 1
fi

exec npx -y @larksuiteoapi/lark-mcp \
  mcp \
  -a "${APP_ID}" \
  -s "${APP_SECRET}" \
  --oauth \
  --token-mode "${TOKEN_MODE}" \
  --domain "${DOMAIN}" \
  "$@"
