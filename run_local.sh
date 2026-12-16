#!/usr/bin/env bash
# Script chạy 1-click cho Linux (HP t520 - Debian 13)
# Cách dùng:
#   ./run_local.sh                        # Tạo Dashboard HTML (kèm AI nếu có GEMINI_API_KEY trong .env)
#   ./run_local.sh --send-email           # Tạo Dashboard + gửi email
#   ./run_local.sh --thinking-level low   # Chạy nhanh hơn với thinking_level=low
#   ./run_local.sh --no-ai                # Chạy thuần crawler không gọi Gemini

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Nạp biến môi trường từ .env nếu tồn tại
if [ -f "$SCRIPT_DIR/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    source "$SCRIPT_DIR/.env"
    set +a
fi

# Ưu tiên Python trong .venv nếu đã tạo, ngược lại dùng python3 hệ thống
if [ -x "$SCRIPT_DIR/.venv/bin/python" ]; then
    PYTHON_BIN="$SCRIPT_DIR/.venv/bin/python"
else
    PYTHON_BIN="$(command -v python3 || command -v python)"
fi

mkdir -p "$SCRIPT_DIR/reports"

exec "$PYTHON_BIN" "$SCRIPT_DIR/combined_crawler.py" \
    --hours 24 \
    --output-dir "$SCRIPT_DIR/reports" \
    "$@"
