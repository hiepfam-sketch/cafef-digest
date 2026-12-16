# CafeF & Báo Đầu Tư — Daily Financial Digest (Gemini AI)

Hệ thống tự động thu thập tin tức tài chính – kinh tế – chứng khoán – đầu tư 24 giờ qua từ **CafeF** (`cafef.vn`) và **Báo Đầu Tư** (`baodautu.vn`), tích hợp **Gemini (`gemini-4-hydrogen`)** để lọc tin trùng, chuẩn hóa 7 trụ cột và viết Tóm tắt điều hành ngay trên Dashboard HTML tương tác.

## Tính năng chính
- **Siêu nhẹ (< 100 MB RAM):** 100% Python thuần, không dùng Chrome hay Selenium, chạy mượt trên HP t520 (Debian 13, 4 GB RAM).
- **Tích hợp Gemini (`gemini-4-hydrogen`):**
  - Hỗ trợ `--thinking-level low|medium` (mặc định `medium`).
  - Python >= 3.10: dùng SDK `google-genai` (Interactions API `client.interactions.create`).
  - Python < 3.10 (Windows cũ) hoặc chưa cài SDK: tự động gọi REST API bằng `urllib.request`.
  - **Fallback an toàn:** thiếu `GEMINI_API_KEY` hoặc lỗi API vẫn xuất Dashboard HTML bình thường không bị gián đoạn.
- **Dashboard HTML tương tác:**
  - Khối **Tóm tắt & Điểm nhấn AI** ở đầu trang (Tóm tắt điều hành, Điểm nhấn chính, Top tin quan trọng nhất giữ nguyên link gốc, Nhận định theo nhóm ngành).
  - Giữ nguyên chế độ Sáng/Tối, đổi Font Times New Roman / Sans-serif, tìm kiếm tức thì, lọc theo nguồn & 7 chuyên mục, xem dạng Thẻ/Danh sách.
  - Xuất đồng thời `reports/latest_dashboard.html` (để ghim Bookmark) và `reports/combined_dashboard_YYYY-MM-DD_HHMMSS.html` (lưu lịch sử).
  - Cờ `--open` tự động mở `reports/latest_dashboard.html` trên trình duyệt (tự bỏ qua an toàn trên máy chủ Linux không giao diện).

---

## 1. Cấu hình biến môi trường (`.env`)

Sao chép tệp mẫu và điền thông tin thật (tệp `.env` đã được đưa vào `.gitignore`, không bị đẩy lên Git):

```bash
cp .env.example .env
nano .env
```

- `GEMINI_API_KEY`: khóa API từ Google AI Studio (bỏ trống nếu muốn chạy chế độ tiêu chuẩn không AI).
- `GEMINI_THINKING_LEVEL`: `medium` (mặc định) hoặc `low`.
- `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `RECIPIENT_EMAIL`: chỉ cần khi bật `--send-email`.

---

## 2. Triển khai trên máy chủ HP t520 (Debian 13)

### Cách A — Docker Compose + Web tĩnh (Khuyên dùng, quản lý được trên Portainer)

Chạy tự động lúc **07:00 sáng giờ Việt Nam** mỗi ngày, đồng thời mở web tĩnh siêu nhẹ (`nginx:alpine`, ~5 MB RAM) ở cổng `8088` để anh ghim bookmark mở thẳng Dashboard từ máy Asus, VAIO hoặc điện thoại:

```bash
git clone https://github.com/hiepfam-sketch/cafef-digest.git ~/cafef-digest
cd ~/cafef-digest
cp .env.example .env
nano .env   # Điền GEMINI_API_KEY và thông tin Gmail (nếu muốn gửi email)

# Bật/tắt gửi email trong compose.yaml (SEND_EMAIL=true hoặc false)
docker compose up -d --build
```

Sau khi chạy xong, mở trình duyệt trên máy Asus/VAIO/điện thoại và ghim bookmark:
- Trong mạng nhà: `http://10.148.80.50:8088/latest_dashboard.html`
- Ngoài nhà (qua Tailscale): `http://100.127.11.7:8088/latest_dashboard.html`

Chạy tay bất kỳ lúc nào:
```bash
docker exec cafef-digest python /app/combined_crawler.py --hours 24 --output-dir /app/reports
```

### Cách B — Chạy trực tiếp trên Debian 13 (Python + systemd timer / cron)

```bash
cd ~/cafef-digest
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
chmod +x run_local.sh

# Chạy thử 1 lần
./run_local.sh --thinking-level medium
```

**Đặt lịch 07:00 sáng giờ VN bằng systemd timer (khuyên dùng):**
```bash
sudo cp deploy/cafef-digest.service deploy/cafef-digest.timer /etc/systemd/system/
# Sửa /etc/systemd/system/cafef-digest.service nếu muốn bỏ --send-email
sudo systemctl daemon-reload
sudo systemctl enable --now cafef-digest.timer
systemctl list-timers cafef-digest.timer
```

**Hoặc dùng `crontab -e`:**
```cron
CRON_TZ=Asia/Ho_Chi_Minh
0 7 * * * /home/hiep/cafef-digest/run_local.sh --send-email >> /home/hiep/cafef-digest/digest.log 2>&1
```

---

## 3. Chạy trên Windows (Asus / VAIO)

1. Tạo tệp `.env` từ `.env.example` (điền `GEMINI_API_KEY`).
2. (Tùy chọn, nếu Python >= 3.10) Cài SDK: `pip install -r requirements.txt`. Nếu dùng Python 3.8/3.9 không cần cài gì thêm, hệ thống tự gọi REST API qua `urllib.request`.
3. Nháy đúp **`run_local.bat`** để chạy 1-click và tự động mở `reports\latest_dashboard.html` trên trình duyệt.
4. **Đặt lịch 07:00 sáng hằng ngày trên Windows (Task Scheduler):**
   Chạy lệnh sau trong Command Prompt (hoặc tạo tác vụ trong *Task Scheduler*):
   ```cmd
   schtasks /Create /SC DAILY /ST 07:00 /TN "CafeF_Daily_Digest" /TR "cmd /c \"C:\duong\dan\cafef-digest\run_local.bat --send-email\"" /F
   ```
   *(Bỏ `--send-email` nếu chỉ muốn tự tạo Dashboard mà không gửi email.)*

---

## Các tùy chọn dòng lệnh (`combined_crawler.py`)

| Cờ | Mặc định | Mô tả |
|---|---|---|
| `--hours` | `24` | Khoảng thời gian cào tin (giờ) |
| `--output-dir` | `./reports` | Thư mục lưu báo cáo |
| `--thinking-level` | `medium` | Mức suy luận của `gemini-4-hydrogen` (`low` hoặc `medium`) |
| `--no-ai` | `False` | Tắt phân tích Gemini, chạy thuần crawler |
| `--open` | `False` | Tự mở `reports/latest_dashboard.html` trên trình duyệt |
| `--send-email` | `False` | Gửi email tổng hợp kèm file Dashboard HTML |
| `--export-docx` | `False` | Xuất thêm tệp Word `.docx` |