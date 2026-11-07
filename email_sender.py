#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CafeF Email Digest Sender
Tự động định dạng bản tin HTML hiện đại, đính kèm file báo cáo Word (.docx)
và gửi qua giao thức SMTP (Gmail hoặc máy chủ mail tùy chọn).
Thiết lập chuẩn: Font Times New Roman, cỡ chữ tối thiểu 12, loại bỏ mục Sống & Lifestyle, 10 - 15 tin nổi bật.
"""

import os
import sys
import re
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

# Danh sách chuyên mục loại bỏ
EXCLUDED_CATEGORIES = {'sống', 'lifestyle', 'song'}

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
    "xã hội": "📰"
}

def is_excluded_article(article):
    """Kiểm tra bài viết có thuộc chuyên mục loại bỏ không"""
    cat = (article.get('category') or '').strip().lower()
    if cat in EXCLUDED_CATEGORIES:
        return True
    url = (article.get('url') or '').lower()
    for exc in EXCLUDED_CATEGORIES:
        if f"/{exc}/" in url:
            return True
    return False

def load_email_config(config_path=None):
    """Đọc cấu hình email từ biến môi trường (ưu tiên khi chạy GitHub Actions) hoặc từ file json"""
    env_sender = os.environ.get("GMAIL_USER") or os.environ.get("SENDER_EMAIL")
    env_app_pwd = os.environ.get("GMAIL_APP_PASSWORD") or os.environ.get("APP_PASSWORD")
    raw_recipient = os.environ.get("RECIPIENT_EMAIL") or ""

    # Tách danh sách email từ chuỗi (hỗ trợ dấu phẩy, chấm phẩy, xuống dòng)
    recipient_candidates = [r.strip() for r in re.split(r'[,;\n\r]+', raw_recipient) if r.strip()]

    # Nếu chưa có người nhận nào hoặc chỉ có người nhận phụ mà chưa có sender, tự động gộp sender
    if not recipient_candidates and env_sender:
        recipient_candidates = [env_sender]
    elif env_sender and all(r.lower() == "tnghia2018@gmail.com" for r in recipient_candidates):
        if env_sender not in recipient_candidates:
            recipient_candidates.insert(0, env_sender)

    # Loại bỏ trùng lặp giữ nguyên thứ tự
    seen = set()
    deduped = []
    for r in recipient_candidates:
        if r.lower() not in seen:
            seen.add(r.lower())
            deduped.append(r)

    env_recipient = ", ".join(deduped) if deduped else (env_sender or "")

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

def build_html_email(articles, date_str, source_name="CafeF", source_domain="cafef.vn", source_url="https://cafef.vn"):
    """Xây dựng nội dung HTML email chuẩn font Times New Roman, cỡ chữ tối thiểu 12"""
    # Lọc bỏ Sống và Lifestyle
    filtered_articles = [a for a in articles if not is_excluded_article(a)]
    total_articles = len(filtered_articles)
    
    # Gom nhóm theo chuyên mục
    groups = {}
    for a in filtered_articles:
        cat = a.get('category') or 'Tin tổng hợp'
        groups.setdefault(cat, []).append(a)
    sorted_cats = sorted(groups.items(), key=lambda x: len(x[1]), reverse=True)

    # Thống kê nhanh chuyên mục (badges)
    badges_html = ""
    for cat, items in sorted_cats:
        icon = CATEGORY_ICONS.get(cat.lower(), "📌")
        badges_html += f"""
        <span style="display:inline-block; font-family:'Times New Roman', Times, serif; background-color:#edf2f7; color:#1a202c; padding:6px 14px; margin:4px 3px; border-radius:16px; font-size:14px; font-weight:600;">
            {icon} {cat}: {len(items)} bài
        </span>
        """

    # Danh sách tin nổi bật theo từng chuyên mục (5 - 10 tin nổi bật mỗi mục)
    sections_html = ""
    for cat, items in sorted_cats:
        icon = CATEGORY_ICONS.get(cat.lower(), "📌")
        
        # Tuyển chọn 5 - 10 bài tiêu biểu nhất có tóm tắt
        valid = [i for i in items if i.get('summary') and len(i.get('summary', '')) > 20]
        if not valid:
            valid = items
        limit = min(10, len(valid))
        featured = valid[:limit]

        items_html = ""
        for idx, item in enumerate(featured, 1):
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

            time_badge = f'<span style="font-family:\'Times New Roman\', Times, serif; font-size:13px; color:#4a5568; background:#edf2f7; padding:2px 8px; border-radius:4px; margin-left:8px; font-style:italic;">{pub_str}</span>' if pub_str else ""
            summary_p = f'<p style="margin:5px 0 0 0; font-family:\'Times New Roman\', Times, serif; font-size:15px; color:#2d3748; line-height:1.6; font-style:italic;">{summary}</p>' if summary else ""

            items_html += f"""
            <div style="margin-bottom:14px; padding:12px 16px; background-color:#ffffff; border-left:4px solid #0f4c81; border-radius:4px; box-shadow:0 1px 4px rgba(0,0,0,0.05);">
                <div style="line-height:1.4;">
                    <span style="font-family:'Times New Roman', Times, serif; font-size:15px; font-weight:bold; color:#0f4c81;">{idx}. </span>
                    <a href="{url}" target="_blank" style="font-family:'Times New Roman', Times, serif; font-size:16px; font-weight:bold; color:#0b5ed7; text-decoration:none;">
                        {title}
                    </a>
                    {time_badge}
                </div>
                {summary_p}
            </div>
            """

        sections_html += f"""
        <div style="margin-top:24px;">
            <div style="font-family:'Times New Roman', Times, serif; font-size:19px; font-weight:bold; color:#0f4c81; padding-bottom:8px; border-bottom:2px solid #cbd5e0; margin-bottom:12px;">
                {icon} {cat} <span style="font-size:14px; font-weight:normal; color:#4a5568;">({len(items)} bài • Chọn lọc {len(featured)} tin tiêu biểu)</span>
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
        <title>{source_name} Digest 24h</title>
    </head>
    <body style="font-family:'Times New Roman', Times, serif; background-color:#f4f7f9; margin:0; padding:16px; color:#1a202c; font-size:15px;">
        <table align="center" border="0" cellpadding="0" cellspacing="0" width="100%" style="max-width:750px; background-color:#ffffff; border-radius:8px; overflow:hidden; box-shadow:0 4px 12px rgba(0,0,0,0.08);">
            <!-- HEADER -->
            <tr>
                <td style="background:linear-gradient(135deg, #0f4c81 0%, #1e6091 100%); padding:28px 24px; text-align:center; color:#ffffff;">
                    <h1 style="margin:0 0 8px 0; font-family:'Times New Roman', Times, serif; font-size:24px; font-weight:bold; letter-spacing:0.5px;">📰 BẢN TIN {source_name.upper()} 24 GIỜ QUA</h1>
                    <p style="margin:0; font-family:'Times New Roman', Times, serif; font-size:15px; opacity:0.95;">
                        Ngày {date_str} • Tổng cộng <strong>{total_articles} bài viết chuyên sâu</strong> từ {source_domain}
                    </p>
                </td>
            </tr>

            <!-- CONTENT BODY -->
            <tr>
                <td style="padding:24px;">
                    <!-- STATS BADGES -->
                    <div style="margin-bottom:20px; text-align:center;">
                        {badges_html}
                    </div>

                    <!-- FEATURED SECTIONS -->
                    {sections_html}

                    <!-- ATTACHMENT NOTICE -->
                    <div style="margin-top:28px; padding:16px; background-color:#ebf8ff; border-radius:6px; border:1px dashed #3182ce; text-align:center;">
                        <span style="font-size:18px;">📎</span>
                        <span style="font-family:'Times New Roman', Times, serif; font-size:15px; color:#2b6cb0; font-weight:bold; margin-left:6px;">
                            Báo cáo Word (.docx) chi tiết toàn bộ các bài báo đã được đính kèm ở email này (Font Times New Roman, cỡ 12+).
                        </span>
                    </div>
                </td>
            </tr>

            <!-- FOOTER -->
            <tr>
                <td style="background-color:#f8fafc; padding:18px 24px; text-align:center; border-top:1px solid #e2e8f0; font-family:'Times New Roman', Times, serif; font-size:14px; color:#718096;">
                    Báo cáo được tổng hợp và tự động gửi bởi <strong>Antigravity AI Assistant</strong> • Nguồn tin: <a href="{source_url}" target="_blank" style="color:#4a5568; text-decoration:none;">{source_domain}</a>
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
        print("[!] Không tìm thấy cấu hình email (biến môi trường hoặc email_config.json).")
        return False

    if not config.get("enabled", True):
        print("[i] Tính năng gửi email đang bị tắt (enabled=false).")
        return False

    sender = config.get("sender_email")
    raw_recipient = config.get("recipient_email")
    app_pwd = config.get("app_password", "").strip()
    smtp_server = config.get("smtp_server", "smtp.gmail.com")
    smtp_port = config.get("smtp_port", 587)

    # Xử lý danh sách nhiều email nhận (hỗ trợ phân tách bằng dấu phẩy, chấm phẩy hoặc mảng list)
    if isinstance(raw_recipient, list):
        recipient_list = [str(r).strip() for r in raw_recipient if str(r).strip()]
    elif isinstance(raw_recipient, str):
        recipient_list = [r.strip() for r in re.split(r'[,;\n\r]+', raw_recipient) if r.strip()]
    else:
        recipient_list = [str(raw_recipient).strip()] if raw_recipient else []

    # Loại bỏ trùng lặp và giữ nguyên thứ tự
    seen = set()
    deduped = []
    for r in recipient_list:
        if r.lower() not in seen:
            seen.add(r.lower())
            deduped.append(r)
    recipient_list = deduped

    if not recipient_list:
        print("[!] Không tìm thấy địa chỉ email người nhận (recipient_email).")
        return False

    recipient_str = ", ".join(recipient_list)

    if not app_pwd:
        print("\n" + "="*60)
        print("[!] CHƯA CÓ MẬT KHẨU ỨNG DỤNG (APP PASSWORD) CỦA GMAIL")
        print("="*60)
        return False

    now = datetime.now(VN_TZ)
    date_str = now.strftime('%d/%m/%Y')

    # Nhận diện nguồn báo (Báo Đầu Tư hoặc CafeF)
    is_baodautu = False
    if docx_path and 'baodautu' in os.path.basename(docx_path).lower():
        is_baodautu = True
    elif articles and any('baodautu.vn' in (a.get('url') or '') for a in articles[:5]):
        is_baodautu = True

    source_name = "Báo Đầu Tư" if is_baodautu else "CafeF"
    source_domain = "baodautu.vn" if is_baodautu else "cafef.vn"
    source_url = "https://baodautu.vn" if is_baodautu else "https://cafef.vn"

    msg = MIMEMultipart('mixed')
    msg['Subject'] = f"📰 [{source_name} Digest] Điểm tin Kinh tế & Đầu tư 24h - {date_str}"
    msg['From'] = f"{source_name} Daily Digest <{sender}>"
    msg['To'] = recipient_str

    # Tạo phần nội dung HTML
    html_content = build_html_email(articles, date_str, source_name=source_name, source_domain=source_domain, source_url=source_url)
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
            server.send_message(msg, to_addrs=recipient_list)
        print(f"[✓] GỬI EMAIL THÀNH CÔNG đến ({len(recipient_list)} người nhận): {recipient_str}")
        return True
    except smtplib.SMTPAuthenticationError:
        print(f"[!] LỖI XÁC THỰC: Mật khẩu ứng dụng Gmail (app_password) không chính xác.")
        return False
    except Exception as e:
        print(f"[!] Lỗi khi gửi email qua SMTP: {e}")
        return False

if __name__ == '__main__':
    reports_dir = os.path.join(SCRIPT_DIR, "..", "reports")
    json_files = [os.path.join(reports_dir, f) for f in os.listdir(reports_dir) if f.endswith('.json')]
    if not json_files:
        print("[!] Chưa có file báo cáo JSON nào để thử nghiệm.")
        sys.exit(1)
    latest_json = max(json_files, key=os.path.getmtime)
    print(f"[*] Đọc dữ liệu từ: {latest_json}")
    with open(latest_json, 'r', encoding='utf-8') as f:
        articles_data = json.load(f)
    
    base_name = os.path.splitext(os.path.basename(latest_json))[0]
    docx_candidate = os.path.join(reports_dir, f"{base_name}.docx")
    docx_file = docx_candidate if os.path.exists(docx_candidate) else None

    send_digest_email(articles_data, docx_path=docx_file)
