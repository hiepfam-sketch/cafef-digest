#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CafeF Email Digest Sender
Tự động định dạng bản tin HTML hiện đại, đính kèm file báo cáo Word (.docx)
và gửi qua giao thức SMTP (Gmail hoặc máy chủ mail tùy chọn).
"""

import os
import sys
import json
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from datetime import datetime, timezone, timedelta

# Đảm bảo mã hóa UTF-8 cho console
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

VN_TZ = timezone(timedelta(hours=7))
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "email_config.json")

CATEGORY_ICONS = {
    "thị trường chứng khoán": "📈",
    "tài chính - ngân hàng": "🏦",
    "kinh tế vĩ mô - đầu tư": "🏛️",
    "doanh nghiệp": "🏢",
    "bất động sản": "🏙️",
    "tài chính quốc tế": "🌐",
    "kinh tế số": "📱",
    "thị trường": "🛍️",
    "smart money": "💰",
    "sống": "☕",
    "lifestyle": "🌿",
    "xã hội": "📰"
}

def load_email_config(config_path=None):
    """Đọc cấu hình email từ biến môi trường (ưu tiên khi chạy GitHub Actions) hoặc từ file json"""
    env_sender = os.environ.get("GMAIL_USER") or os.environ.get("SENDER_EMAIL")
    env_app_pwd = os.environ.get("GMAIL_APP_PASSWORD") or os.environ.get("APP_PASSWORD")
    env_recipient = os.environ.get("RECIPIENT_EMAIL") or env_sender

    if env_sender and env_app_pwd:
        return {
            "smtp_server": os.environ.get("SMTP_SERVER", "smtp.gmail.com"),
            "smtp_port": int(os.environ.get("SMTP_PORT", 587)),
            "sender_email": env_sender,
            "app_password": env_app_pwd,
            "recipient_email": env_recipient,
            "enabled": True
        }

    target_path = config_path or CONFIG_FILE
    if not os.path.exists(target_path):
        return None
    try:
        with open(target_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        print(f"[!] Lỗi khi đọc file cấu hình email: {e}")
        return None

def build_html_email(articles, date_str):
    """Xây dựng nội dung HTML email chuẩn hiển thị đẹp mắt trên cả điện thoại và máy tính"""
    total_articles = len(articles)
    
    # Gom nhóm theo chuyên mục
    groups = {}
    for a in articles:
        cat = a.get('category') or 'Tin tổng hợp'
        groups.setdefault(cat, []).append(a)
    sorted_cats = sorted(groups.items(), key=lambda x: len(x[1]), reverse=True)

    # Thống kê nhanh chuyên mục (badges)
    badges_html = ""
    for cat, items in sorted_cats[:8]:
        icon = CATEGORY_ICONS.get(cat.lower(), "📌")
        badges_html += f"""
        <span style="display:inline-block; background-color:#edf2f7; color:#2d3748; padding:5px 12px; margin:4px 3px; border-radius:16px; font-size:12px; font-weight:600;">
            {icon} {cat}: {len(items)}
        </span>
        """

    # Danh sách tin nổi bật theo từng chuyên mục
    sections_html = ""
    for cat, items in sorted_cats:
        icon = CATEGORY_ICONS.get(cat.lower(), "📌")
        # Lấy 3 - 5 bài tiêu biểu có tóm tắt
        valid = [i for i in items if i.get('summary') and len(i.get('summary', '')) > 20]
        if not valid:
            valid = items
        featured = valid[:min(4, len(valid))]

        items_html = ""
        for item in featured:
            title = item.get('title', '')
            url = item.get('url', '#')
            summary = item.get('summary', '')
            
            pub_str = ""
            if item.get('pub_date'):
                if isinstance(item['pub_date'], str):
                    try:
                        dt = datetime.fromisoformat(item['pub_date'])
                        pub_str = dt.strftime('%H:%M %d/%m')
                    except Exception:
                        pub_str = item['pub_date'][:16]
                else:
                    pub_str = item['pub_date'].strftime('%H:%M %d/%m')

            time_badge = f'<span style="font-size:11px; color:#718096; background:#f7fafc; padding:2px 6px; border-radius:4px; margin-left:6px;">{pub_str}</span>' if pub_str else ""
            summary_p = f'<p style="margin:4px 0 0 0; font-size:13px; color:#4a5568; line-height:1.5; font-style:italic;">{summary}</p>' if summary else ""

            items_html += f"""
            <div style="margin-bottom:12px; padding:10px 14px; background-color:#ffffff; border-left:3px solid #0056b3; border-radius:4px; box-shadow:0 1px 3px rgba(0,0,0,0.04);">
                <a href="{url}" target="_blank" style="font-size:14px; font-weight:700; color:#0b5ed7; text-decoration:none; line-height:1.4;">
                    {title}
                </a>
                {time_badge}
                {summary_p}
            </div>
            """

        sections_html += f"""
        <div style="margin-top:20px;">
            <div style="font-size:15px; font-weight:bold; color:#0f4c81; padding-bottom:6px; border-bottom:2px solid #e2e8f0; margin-bottom:10px;">
                {icon} {cat} <span style="font-size:12px; font-weight:normal; color:#718096;">({len(items)} bài)</span>
            </div>
            {items_html}
        </div>
        """

    html = f"""
    <!DOCTYPE html>
    <html lang="vi">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>CafeF Digest 24h</title>
    </head>
    <body style="font-family:-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color:#f4f7f9; margin:0; padding:16px; color:#2d3748;">
        <table align="center" border="0" cellpadding="0" cellspacing="0" width="100%" style="max-width:680px; background-color:#ffffff; border-radius:8px; overflow:hidden; box-shadow:0 4px 12px rgba(0,0,0,0.08);">
            <!-- HEADER -->
            <tr>
                <td style="background:linear-gradient(135deg, #0f4c81 0%, #1e6091 100%); padding:24px 20px; text-align:center; color:#ffffff;">
                    <h1 style="margin:0 0 6px 0; font-size:22px; font-weight:bold; letter-spacing:0.5px;">📰 BẢN TIN CAFEF 24 GIỜ QUA</h1>
                    <p style="margin:0; font-size:13px; opacity:0.9;">
                        Ngày {date_str} • Tổng cộng <strong>{total_articles} bài viết</strong> từ CafeF.vn
                    </p>
                </td>
            </tr>

            <!-- CONTENT BODY -->
            <tr>
                <td style="padding:20px;">
                    <!-- STATS BADGES -->
                    <div style="margin-bottom:16px; text-align:center;">
                        {badges_html}
                    </div>

                    <!-- FEATURED SECTIONS -->
                    {sections_html}

                    <!-- ATTACHMENT NOTICE -->
                    <div style="margin-top:25px; padding:14px; background-color:#ebf8ff; border-radius:6px; border:1px dashed #3182ce; text-align:center;">
                        <span style="font-size:16px;">📎</span>
                        <span style="font-size:13px; color:#2b6cb0; font-weight:600; margin-left:6px;">
                            Báo cáo Word (.docx) chi tiết 300+ bài báo đã được đính kèm ở email này.
                        </span>
                    </div>
                </td>
            </tr>

            <!-- FOOTER -->
            <tr>
                <td style="background-color:#f8fafc; padding:16px 20px; text-align:center; border-top:1px solid #e2e8f0; font-size:12px; color:#a0aec0;">
                    Báo cáo được tổng hợp và tự động gửi bởi <strong>Antigravity AI Assistant</strong> • Nguồn: <a href="https://cafef.vn" target="_blank" style="color:#718096; text-decoration:none;">cafef.vn</a>
                </td>
            </tr>
        </table>
    </body>
    </html>
    """
    return html

def send_digest_email(articles, docx_path=None, config_path=None):
    """Gửi email báo cáo đến địa chỉ được cấu hình"""
    config = load_email_config(config_path)
    if not config:
        print("[!] Không tìm thấy file email_config.json.")
        return False

    if not config.get("enabled", True):
        print("[i] Tính năng gửi email đang bị tắt (enabled=false).")
        return False

    sender = config.get("sender_email")
    recipient = config.get("recipient_email")
    app_pwd = config.get("app_password", "").strip()
    smtp_server = config.get("smtp_server", "smtp.gmail.com")
    smtp_port = config.get("smtp_port", 587)

    if not app_pwd:
        print("\n" + "="*60)
        print("[!] CHƯA CÓ MẬT KHẨU ỨNG DỤNG (APP PASSWORD) CỦA GMAIL")
        print("="*60)
        print(f"Hệ thống đã chuẩn bị sẵn để gửi đến: {recipient}")
        print("Để kích hoạt gửi mail tự động:")
        print("1. Truy cập https://myaccount.google.com/apppasswords")
        print("2. Đăng nhập tài khoản Google của bạn, đặt tên ứng dụng (VD: Antigravity)")
        print("3. Google sẽ cấp mã 16 chữ cái (dạng: xxxx xxxx xxxx xxxx)")
        print(f"4. Điền mã đó vào mục 'app_password' trong file:")
        print(f"   {CONFIG_FILE}")
        print("="*60 + "\n")
        return False

    now = datetime.now(VN_TZ)
    date_str = now.strftime('%d/%m/%Y')

    msg = MIMEMultipart('mixed')
    msg['Subject'] = f"📰 [CafeF Digest] Điểm tin Kinh tế & Thị trường 24h - {date_str}"
    msg['From'] = f"CafeF Daily Digest <{sender}>"
    msg['To'] = recipient

    # Tạo phần nội dung HTML
    html_content = build_html_email(articles, date_str)
    part_html = MIMEText(html_content, 'html', 'utf-8')
    msg.attach(part_html)

    # Đính kèm file docx nếu có
    if docx_path and os.path.exists(docx_path):
        try:
            with open(docx_path, 'rb') as f:
                part_file = MIMEBase('application', 'vnd.openxmlformats-officedocument.wordprocessingml.document')
                part_file.set_payload(f.read())
            encoders.encode_base64(part_file)
            filename = os.path.basename(docx_path)
            part_file.add_header('Content-Disposition', f'attachment; filename="{filename}"')
            msg.attach(part_file)
            print(f"[*] Đã đính kèm tệp: {filename}")
        except Exception as e:
            print(f"[!] Lỗi khi đính kèm file .docx: {e}")

    # Gửi qua SMTP
    try:
        print(f"[*] Đang kết nối tới máy chủ SMTP {smtp_server}:{smtp_port}...")
        with smtplib.SMTP(smtp_server, smtp_port, timeout=25) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(sender, app_pwd)
            server.send_message(msg)
        print(f"[✓] GỬI EMAIL THÀNH CÔNG đến: {recipient}")
        return True
    except smtplib.SMTPAuthenticationError:
        print(f"[!] LỖI XÁC THỰC: Mật khẩu ứng dụng Gmail (app_password) không chính xác.")
        return False
    except Exception as e:
        print(f"[!] Lỗi khi gửi email qua SMTP: {e}")
        return False

if __name__ == '__main__':
    # Hỗ trợ test độc lập bằng cách lấy file json mới nhất trong reports
    reports_dir = os.path.join(SCRIPT_DIR, "..", "reports")
    json_files = [os.path.join(reports_dir, f) for f in os.listdir(reports_dir) if f.endswith('.json')]
    if not json_files:
        print("[!] Chưa có file báo cáo JSON nào để thử nghiệm.")
        sys.exit(1)
    latest_json = max(json_files, key=os.path.getmtime)
    print(f"[*] Đọc dữ liệu từ: {latest_json}")
    with open(latest_json, 'r', encoding='utf-8') as f:
        articles_data = json.load(f)
    
    # Tìm file docx tương ứng
    base_name = os.path.splitext(os.path.basename(latest_json))[0]
    docx_candidate = os.path.join(reports_dir, f"{base_name}.docx")
    docx_file = docx_candidate if os.path.exists(docx_candidate) else None

    send_digest_email(articles_data, docx_path=docx_file)
