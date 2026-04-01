#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNNER="${ROOT_DIR}/scripts/run_lark_mcp_from_keychain.sh"
LOGIN_HELPER="${ROOT_DIR}/scripts/login_lark_mcp_from_keychain.sh"
KEYCHAIN_APP_ID_SERVICE="${LARK_MCP_APP_ID_SERVICE:-codex-feishu-mcp-app-id}"
KEYCHAIN_APP_SECRET_SERVICE="${LARK_MCP_APP_SECRET_SERVICE:-codex-feishu-mcp-app-secret}"
TOKEN_MODE="${LARK_TOKEN_MODE:-auto}"

if ! command -v codex >/dev/null 2>&1; then
  echo "codex CLI is not installed or not in PATH." >&2
  exit 1
fi

if ! command -v security >/dev/null 2>&1; then
  echo "macOS security CLI is not installed or not in PATH." >&2
  exit 1
fi

APP_ID="${FEISHU_APP_ID:-${LARK_APP_ID:-}}"
APP_SECRET="${FEISHU_APP_SECRET:-${LARK_APP_SECRET:-}}"

if [[ -z "${APP_ID}" ]]; then
  read -r -p "Feishu App ID: " APP_ID
fi

if [[ -z "${APP_SECRET}" ]]; then
  read -r -s -p "Feishu App Secret: " APP_SECRET
  printf '\n'
fi

if [[ -z "${APP_ID}" || -z "${APP_SECRET}" ]]; then
  echo "App ID and App Secret are required." >&2
  exit 1
fi

security add-generic-password -U -a "${USER}" -s "${KEYCHAIN_APP_ID_SERVICE}" -w "${APP_ID}" >/dev/null
security add-generic-password -U -a "${USER}" -s "${KEYCHAIN_APP_SECRET_SERVICE}" -w "${APP_SECRET}" >/dev/null

if codex mcp get lark-mcp >/dev/null 2>&1; then
  codex mcp remove lark-mcp >/dev/null
fi

codex mcp add lark-mcp -- "${RUNNER}"

echo "Added Codex MCP server 'lark-mcp' using macOS Keychain-backed credentials."
echo "Default token mode: ${TOKEN_MODE}"
echo "Before first user-token login, set the OAuth redirect URL to http://localhost:3000/callback in the Feishu/Lark developer console."
echo "Then run: bash ${LOGIN_HELPER}"
