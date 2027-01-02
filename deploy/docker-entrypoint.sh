#!/usr/bin/env bash
set -euo pipefail

# Tham so mac dinh: chon SEND_EMAIL=true/false, PUBLISH_GITHUB=true/false va THINKING_LEVEL=low/medium trong .env
EXTRA_ARGS=""
if [ "${SEND_EMAIL:-false}" = "true" ]; then
    EXTRA_ARGS="$EXTRA_ARGS --send-email"
fi
if [ "${PUBLISH_GITHUB:-false}" = "true" ]; then
    EXTRA_ARGS="$EXTRA_ARGS --publish-github"
fi
if [ -n "${GEMINI_THINKING_LEVEL:-}" ]; then
    EXTRA_ARGS="$EXTRA_ARGS --thinking-level ${GEMINI_THINKING_LEVEL}"
fi

# Ghi lich cron chay 06:30 gio Viet Nam (xong truoc 07:00, tranh gio cao diem dung Fold 5)
CRON_SCHEDULE="${CRON_SCHEDULE:-30 6 * * *}"

# Xuat bien moi truong cho cron job (tranh mat LOCAL_AI_* / GEMINI_API_KEY / GMAIL_* / PUBLISH_* / ARCHIVE_* trong cron)
printenv | grep -E '^(LOCAL_AI_|OPENAI_|GEMINI_|GOOGLE_|GMAIL_|SENDER_|APP_PASSWORD|RECIPIENT_|SMTP_|PUBLISH_|ARCHIVE_|GITHUB_TOKEN|TZ=|PATH=)' > /etc/environment || true

cat <<EOF > /etc/cron.d/cafef-digest
SHELL=/bin/bash
PATH=/usr/local/bin:/usr/bin:/bin
TZ=Asia/Ho_Chi_Minh
${CRON_SCHEDULE} root set -a && . /etc/environment && set +a && cd /app && /usr/local/bin/python /app/combined_crawler.py --hours 24 --output-dir /app/reports ${EXTRA_ARGS} >> /proc/1/fd/1 2>&1
EOF
chmod 0644 /etc/cron.d/cafef-digest

# Chay ngay 1 lan khi container khoi dong neu RUN_ON_START=true
if [ "${RUN_ON_START:-true}" = "true" ]; then
    echo "[*] RUN_ON_START=true -> Chạy tổng hợp lần đầu..."
    /usr/local/bin/python /app/combined_crawler.py --hours 24 --output-dir /app/reports ${EXTRA_ARGS} || true
fi

echo "[*] Đã nạp lịch cron '${CRON_SCHEDULE}' (TZ=${TZ:-Asia/Ho_Chi_Minh}). Đang chờ phiên chạy tiếp theo..."
exec cron -f
