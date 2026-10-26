#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Báo Đầu Tư 24h News Digest Crawler & Word Document Exporter
Tự động thu thập, phân loại, tổng hợp tin tiêu biểu từ https://baodautu.vn/
trong vòng 24 giờ qua và xuất báo cáo Markdown / JSON / Word (.docx).
Thiết lập chuẩn: Font Times New Roman, cỡ chữ tối thiểu 12, lọc bỏ chuyên mục đời sống ngoài lề, 10 - 15 tin nổi bật mỗi mục.
"""

import os
import sys
import re
import html
import json
import argparse
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.request

# Hỗ trợ Word (.docx)
try:
    import docx
    from docx.shared import Inches, Pt, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    from docx.opc.constants import RELATIONSHIP_TYPE
    DOCX_AVAILABLE = True
except ImportError:
    DOCX_AVAILABLE = False

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from email_sender import send_digest_email
    EMAIL_AVAILABLE = True
except ImportError:
    EMAIL_AVAILABLE = False

# Đảm bảo mã hóa UTF-8 cho console
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

VN_TZ = timezone(timedelta(hours=7))
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"

# Danh sách chuyên mục trọng tâm của Báo Đầu Tư để quét
CATEGORY_DISCOVERY_URLS = [
    'https://baodautu.vn/',
    'https://baodautu.vn/thoi-su-dau-tu-d1/',
    'https://baodautu.vn/toan-canh-dau-tu-d2/',
    'https://baodautu.vn/kinh-doanh-d3/',
    'https://baodautu.vn/doanh-nhan-d4/',
    'https://baodautu.vn/ngan-hang--bao-hiem-d5/',
    'https://baodautu.vn/dau-tu-tai-chinh-d6/',
    'https://baodautu.vn/thi-truong-dia-oc-d7/',
    'https://baodautu.vn/kinh-te-so-d77/',
    'https://baodautu.vn/suc-khoe-doanh-nghiep-d53/',
    'https://baodautu.vn/quoc-te-d54/',
    'https://baodautu.vn/dau-tu-va-phap-luat-d41/',
    'https://baodautu.vn/phat-trien-ben-vung-d52/',
    'https://baodautu.vn/khoa-hoc-va-cong-nghe-d10/',
    'https://baodautu.vn/diem-tin-noi-bat-d76/'
]

# Chuyên mục bị loại bỏ (đời sống, du lịch, quảng bá ngoài lề)
EXCLUDED_CATEGORIES = {'đời sống', 'doi song', 'du lịch', 'du lich', 'mục thông tin quảng bá', 'thông tin quảng bá'}

def is_excluded_article(article):
    """Kiểm tra bài viết có thuộc chuyên mục loại bỏ không"""
    cat = (article.get('category') or '').strip().lower()
    if any(exc in cat for exc in EXCLUDED_CATEGORIES):
        return True
    url = (article.get('url') or '').lower()
    for exc in ['doi-song', 'du-lich', 'quang-ba']:
        if exc in url:
            return True
    return False

def fetch_links_from_page(page_url):
    """Trích xuất tất cả các liên kết bài viết từ một trang chuyên mục"""
    req = urllib.request.Request(page_url, headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            content = r.read().decode('utf-8', errors='ignore')
        links = re.findall(r'href=["\'](https://baodautu\.vn/[^"\']*?-d\d+\.html)["\']', content)
        return set(links)
    except Exception as e:
        print(f"[!] Lỗi khi quét {page_url}: {e}")
        return set()

def fetch_article_detail(url):
    """Tải và phân tích chi tiết tiêu đề, chuyên mục, sapo và thời gian đăng"""
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            content = r.read().decode('utf-8', errors='ignore')

        # 1. Chuyên mục (Category)
        cat = ""
        cat_m = re.search(r'<div class=["\']fs16 text-uppercase [^"\']*["\']>\s*<a[^>]*>(.*?)</a>', content, re.DOTALL)
        if cat_m:
            cat = html.unescape(cat_m.group(1)).strip()

        # 2. Tiêu đề (Title)
        title = ""
        title_m = re.search(r'<div class=["\']title-detail["\']>(.*?)</div>', content, re.DOTALL)
        if title_m:
            title = html.unescape(title_m.group(1)).strip()
        if not title:
            title_tag = re.search(r'<title>(.*?)(?:\s*-\s*Báo Đầu Tư.*?)?</title>', content, re.I)
            if title_tag:
                title = html.unescape(title_tag.group(1)).strip()

        # 3. Thời gian đăng (Publication Date)
        pub_date = None
        time_m = re.search(r'<span class=["\']post-time["\']>\s*-\s*(\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2})</span>', content)
        if time_m:
            try:
                pub_date = datetime.strptime(time_m.group(1).strip(), "%d/%m/%Y %H:%M").replace(tzinfo=VN_TZ)
            except Exception:
                pass

        # 4. Tóm tắt (Sapo)
        sapo = ""
        sapo_m = re.search(r'<meta name=["\']description["\']\s+content=["\']([^"\']+)["\']', content)
        if not sapo_m:
            sapo_m = re.search(r'<meta property=["\']og:description["\']\s+content=["\']([^"\']+)["\']', content)
        if sapo_m:
            sapo = html.unescape(sapo_m.group(1)).strip()

        return {
            'url': url,
            'title': title,
            'category': cat or 'Thời sự Đầu tư',
            'pub_date': pub_date,
            'summary': sapo
        }
    except Exception:
        return None

def crawl_baodautu_news(hours=24, max_workers=25):
    """Hàm chính điều phối cào tin tức Báo Đầu Tư trong N giờ qua"""
    now = datetime.now(VN_TZ)
    cutoff_time = now - timedelta(hours=hours)

    print(f"[*] Thu thập tin tức Báo Đầu Tư từ: {cutoff_time.strftime('%Y-%m-%d %H:%M:%S %Z')} đến {now.strftime('%Y-%m-%d %H:%M:%S %Z')}")
    print(f"[*] Quét {len(CATEGORY_DISCOVERY_URLS)} trang chuyên mục để tìm bài viết...")

    all_links = set()
    with ThreadPoolExecutor(max_workers=min(len(CATEGORY_DISCOVERY_URLS), 10)) as executor:
        futures = [executor.submit(fetch_links_from_page, u) for u in CATEGORY_DISCOVERY_URLS]
        for f in as_completed(futures):
            all_links.update(f.result())

    print(f"[*] Tìm thấy {len(all_links)} bài viết ứng viên. Đang tải chi tiết với {max_workers} threads...")

    enriched_articles = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(fetch_article_detail, link): link for link in all_links}
        for f in as_completed(futures):
            res = f.result()
            if res and res.get('pub_date') and res['pub_date'] >= cutoff_time:
                enriched_articles.append(res)

    # Lọc bỏ chuyên mục đời sống ngoài lề
    filtered_articles = [a for a in enriched_articles if not is_excluded_article(a)]
    filtered_articles.sort(key=lambda x: x['pub_date'], reverse=True)

    print(f"[✓] Đã lọc và tổng hợp được {len(filtered_articles)} bài viết Báo Đầu Tư đăng trong 24 giờ qua.")
    return filtered_articles

def group_by_category(articles):
    """Gom nhóm bài viết theo chuyên mục"""
    groups = {}
    for a in articles:
        cat = a.get('category') or 'Thời sự Đầu tư'
        groups.setdefault(cat, []).append(a)
    return groups

def get_category_synthesis(cat_name, items):
    """Tuyển chọn 10 - 15 tin nổi bật của từng chuyên mục"""
    valid_items = [i for i in items if i.get('summary') and len(i.get('summary', '')) > 20]
    if not valid_items:
        valid_items = items
    
    limit = min(15, len(valid_items))
    featured = valid_items[:limit]

    overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Cập nhật các thông tin chính sách đầu tư, chuyển động kinh doanh và dự án trọng điểm được phản ánh trên Báo Đầu Tư."
    lower_cat = cat_name.lower()
    if "thời sự" in lower_cat or "toàn cảnh" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Trọng tâm phản ánh các chỉ đạo điều hành vĩ mô, thảo luận chính sách tại Quốc hội, giải ngân vốn đầu tư công và các hiệp định hợp tác quốc tế."
    elif "ngân hàng" in lower_cat or "tài chính" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Tiêu điểm tập trung vào thanh khoản hệ thống, định hướng lãi suất, thị trường trái phiếu doanh nghiệp và dòng vốn tín dụng hỗ trợ tăng trưởng."
    elif "địa ốc" in lower_cat or "bất động sản" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Cập nhật tiến độ hoàn thiện luật Đất đai - Nhà ở, quy hoạch đô thị các địa phương và tình hình triển khai các dự án nhà ở xã hội, bất động sản công nghiệp."
    elif "doanh nghiệp" in lower_cat or "kinh doanh" in lower_cat or "doanh nhân" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Bao quát tình hình sản xuất kinh doanh, kết quả quý 3/2026, cơ hội mở rộng thị trường xuất khẩu và chiến lược thích ứng của doanh nghiệp."

    return {
        'overview': overview,
        'featured': featured
    }

def add_docx_hyperlink(paragraph, url, text, color="0B5ED7", underline=True):
    """Thêm liên kết vào Word (Font Times New Roman, cỡ 12)"""
    if not DOCX_AVAILABLE:
        return
    try:
        part = paragraph.part
        r_id = part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
        hyperlink = parse_xml(f'<w:hyperlink xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="{r_id}" w:history="1"/>')
        new_run = parse_xml(f'<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>')
        rPr = parse_xml(f'<w:rPr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman"/><w:sz w:val="24"/><w:szCs w:val="24"/><w:b/><w:color w:val="{color}"/><w:u w:val="{"single" if underline else "none"}"/></w:rPr>')
        new_run.append(rPr)
        t = parse_xml(f'<w:t xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xml:space="preserve">{html.escape(text)}</w:t>')
        new_run.append(t)
        hyperlink.append(new_run)
        paragraph._p.append(hyperlink)
    except Exception:
        run = paragraph.add_run(text)
        run.font.name = "Times New Roman"
        run.font.size = Pt(12)
        run.font.bold = True
        run.font.color.rgb = RGBColor(11, 94, 215)
        run.font.underline = underline

def export_docx_report(articles, output_dir):
    """Xuất file Word Báo Đầu Tư: Font Times New Roman, cỡ chữ tối thiểu 12"""
    if not DOCX_AVAILABLE:
        return None

    now = datetime.now(VN_TZ)
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H%M%S')
    docx_path = os.path.join(output_dir, f"baodautu_digest_{date_str}_{time_str}.docx")

    doc = docx.Document()

    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)

    style_normal = doc.styles['Normal']
    font_normal = style_normal.font
    font_normal.name = 'Times New Roman'
    font_normal.size = Pt(12)
    font_normal.color.rgb = RGBColor(33, 37, 41)

    # Tiêu đề
    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_before = Pt(0)
    title_p.paragraph_format.space_after = Pt(4)
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run_t = title_p.add_run("BÁO CÁO TỔNG HỢP TIN TỨC BÁO ĐẦU TƯ (24 GIỜ QUA)")
    run_t.font.name = "Times New Roman"
    run_t.font.size = Pt(18)
    run_t.font.bold = True
    run_t.font.color.rgb = RGBColor(15, 76, 129)

    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_p.paragraph_format.space_after = Pt(16)
    run_sub = sub_p.add_run(f"Thời gian quét: {now.strftime('%d/%m/%Y %H:%M:%S')}  |  Nguồn: Báo Đầu Tư (baodautu.vn)  |  Tổng số bài viết: {len(articles)} bài")
    run_sub.font.name = "Times New Roman"
    run_sub.font.size = Pt(12)
    run_sub.font.italic = True
    run_sub.font.color.rgb = RGBColor(108, 117, 125)

    groups = group_by_category(articles)
    sorted_cats = sorted(groups.items(), key=lambda x: len(x[1]), reverse=True)

    # I. BẢNG THỐNG KÊ
    h1 = doc.add_heading(level=1)
    h1.paragraph_format.space_before = Pt(14)
    h1.paragraph_format.space_after = Pt(6)
    r1 = h1.add_run("I. BẢNG THỐNG KÊ SỐ LƯỢNG TIN THEO CHUYÊN MỤC")
    r1.font.name = "Times New Roman"
    r1.font.size = Pt(15)
    r1.font.bold = True
    r1.font.color.rgb = RGBColor(15, 76, 129)

    table = doc.add_table(rows=1, cols=3)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    hdr_cells = table.rows[0].cells
    hdr_cells[0].text = "STT"
    hdr_cells[1].text = "Chuyên mục Báo Đầu Tư"
    hdr_cells[2].text = "Số lượng bài viết"
    
    widths = [Inches(0.8), Inches(3.8), Inches(1.8)]
    for i, w in enumerate(widths):
        hdr_cells[i].width = w

    for cell in hdr_cells:
        cell_p = cell.paragraphs[0]
        cell_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for r in cell_p.runs:
            r.font.name = "Times New Roman"
            r.font.bold = True
            r.font.size = Pt(12)
            r.font.color.rgb = RGBColor(255, 255, 255)
        shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="0F4C81"/>')
        cell._tc.get_or_add_tcPr().append(shading)

    for idx, (cat, items) in enumerate(sorted_cats, 1):
        row_cells = table.add_row().cells
        for i, w in enumerate(widths):
            row_cells[i].width = w
            
        row_cells[0].text = str(idx)
        row_cells[0].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        row_cells[1].text = cat
        row_cells[2].text = f"{len(items)} bài"
        row_cells[2].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER

        if idx % 2 == 0:
            for cell in row_cells:
                shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="F2F5F8"/>')
                cell._tc.get_or_add_tcPr().append(shading)

        for cell in row_cells:
            for r in cell.paragraphs[0].runs:
                r.font.name = "Times New Roman"
                r.font.size = Pt(12)

    doc.add_paragraph().paragraph_format.space_after = Pt(10)

    # II. ĐIỂM TIN TIÊU BIỂU 10 - 15 TIN
    h2 = doc.add_heading(level=1)
    h2.paragraph_format.space_before = Pt(16)
    h2.paragraph_format.space_after = Pt(8)
    r2 = h2.add_run("II. ĐIỂM TIN TIÊU BIỂU THEO TỪNG CHUYÊN MỤC (10 - 15 TIN NỔI BẬT)")
    r2.font.name = "Times New Roman"
    r2.font.size = Pt(15)
    r2.font.bold = True
    r2.font.color.rgb = RGBColor(15, 76, 129)

    desc_p = doc.add_paragraph()
    desc_p.paragraph_format.space_after = Pt(10)
    desc_run = desc_p.add_run("Phần này tuyển chọn 10–15 bài viết quan trọng nhất trong 24 giờ qua của từng chuyên mục trên Báo Đầu Tư:")
    desc_run.font.name = "Times New Roman"
    desc_run.font.italic = True
    desc_run.font.size = Pt(12)

    for cat, items in sorted_cats:
        synth = get_category_synthesis(cat, items)
        
        h_cat = doc.add_heading(level=2)
        h_cat.paragraph_format.space_before = Pt(12)
        h_cat.paragraph_format.space_after = Pt(4)
        rcat = h_cat.add_run(f"📌 {cat} ({len(items)} bài)")
        rcat.font.name = "Times New Roman"
        rcat.font.size = Pt(14)
        rcat.font.bold = True
        rcat.font.color.rgb = RGBColor(27, 85, 155)

        box_p = doc.add_paragraph()
        box_p.paragraph_format.left_indent = Inches(0.2)
        box_p.paragraph_format.space_after = Pt(6)
        r_box_title = box_p.add_run("Khái quát: ")
        r_box_title.font.name = "Times New Roman"
        r_box_title.font.bold = True
        r_box_title.font.size = Pt(12)
        
        r_box_text = box_p.add_run(synth['overview'])
        r_box_text.font.name = "Times New Roman"
        r_box_text.font.size = Pt(12)
        r_box_text.font.italic = True

        for f_item in synth['featured']:
            f_p = doc.add_paragraph()
            f_p.paragraph_format.left_indent = Inches(0.25)
            f_p.paragraph_format.space_after = Pt(4)
            
            bullet_run = f_p.add_run("• ")
            bullet_run.font.name = "Times New Roman"
            bullet_run.font.size = Pt(12)
            bullet_run.font.bold = True
            
            add_docx_hyperlink(f_p, f_item.get('url'), f_item.get('title'), color="0B5ED7", underline=True)
            
            if f_item.get('pub_date'):
                pdate_str = f_item['pub_date'].strftime('%H:%M %d/%m')
                run_time = f_p.add_run(f"  ({pdate_str})")
                run_time.font.name = "Times New Roman"
                run_time.font.size = Pt(12)
                run_time.font.italic = True
                run_time.font.color.rgb = RGBColor(110, 110, 110)

            if f_item.get('summary'):
                s_p = doc.add_paragraph()
                s_p.paragraph_format.left_indent = Inches(0.5)
                s_p.paragraph_format.space_after = Pt(6)
                s_run = s_p.add_run(f_item.get('summary'))
                s_run.font.name = "Times New Roman"
                s_run.font.size = Pt(12)
                s_run.font.color.rgb = RGBColor(60, 60, 60)

    # III. DANH MỤC CHI TIẾT
    doc.add_page_break()
    h3 = doc.add_heading(level=1)
    h3.paragraph_format.space_before = Pt(16)
    h3.paragraph_format.space_after = Pt(8)
    r3 = h3.add_run("III. DANH MỤC CHI TIẾT TOÀN BỘ BÀI VIẾT BÁO ĐẦU TƯ")
    r3.font.name = "Times New Roman"
    r3.font.size = Pt(15)
    r3.font.bold = True
    r3.font.color.rgb = RGBColor(15, 76, 129)

    for cat, items in sorted_cats:
        h_cat = doc.add_heading(level=2)
        h_cat.paragraph_format.space_before = Pt(12)
        h_cat.paragraph_format.space_after = Pt(4)
        rcat = h_cat.add_run(f"📂 {cat} ({len(items)} bài)")
        rcat.font.name = "Times New Roman"
        rcat.font.size = Pt(14)
        rcat.font.bold = True
        rcat.font.color.rgb = RGBColor(33, 37, 41)

        for item in items:
            p_art = doc.add_paragraph()
            p_art.paragraph_format.left_indent = Inches(0.15)
            p_art.paragraph_format.space_after = Pt(3)

            bullet_r = p_art.add_run("- ")
            bullet_r.font.name = "Times New Roman"
            bullet_r.font.size = Pt(12)
            bullet_r.font.bold = True

            add_docx_hyperlink(p_art, item.get('url'), item.get('title'), color="0B5ED7", underline=True)

            if item.get('pub_date'):
                pdate_str = item['pub_date'].strftime('%H:%M %d/%m')
                r_time = p_art.add_run(f"  [{pdate_str}]")
                r_time.font.name = "Times New Roman"
                r_time.font.size = Pt(12)
                r_time.font.italic = True
                r_time.font.color.rgb = RGBColor(110, 110, 110)

            if item.get('summary'):
                p_sum = doc.add_paragraph()
                p_sum.paragraph_format.left_indent = Inches(0.35)
                p_sum.paragraph_format.space_after = Pt(4)
                r_s = p_sum.add_run(item.get('summary'))
                r_s.font.name = "Times New Roman"
                r_s.font.size = Pt(12)
                r_s.font.color.rgb = RGBColor(80, 80, 80)

    doc.save(docx_path)
    return docx_path

def export_reports(articles, output_dir):
    """Xuất báo cáo Báo Đầu Tư đầy đủ cả 3 định dạng: Markdown, JSON và Word (.docx)"""
    os.makedirs(output_dir, exist_ok=True)
    now = datetime.now(VN_TZ)
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H%M%S')
    
    # 1. JSON Export
    json_path = os.path.join(output_dir, f"baodautu_digest_{date_str}_{time_str}.json")
    json_data = []
    for a in articles:
        json_data.append({
            'title': a.get('title'),
            'category': a.get('category'),
            'summary': a.get('summary'),
            'url': a.get('url'),
            'pub_date': a.get('pub_date').isoformat() if a.get('pub_date') else None
        })
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(json_data, f, ensure_ascii=False, indent=2)

    # 2. Markdown Export
    md_path = os.path.join(output_dir, f"baodautu_digest_{date_str}_{time_str}.md")
    groups = group_by_category(articles)
    sorted_cats = sorted(groups.items(), key=lambda x: len(x[1]), reverse=True)

    with open(md_path, 'w', encoding='utf-8') as f:
        f.write(f"# 📰 Báo Cáo Tổng Hợp Tin Tức Báo Đầu Tư 24 Giờ Qua\n\n")
        f.write(f"> **Thời gian tạo:** {now.strftime('%d/%m/%Y %H:%M:%S')} (Giờ Hà Nội)\n")
        f.write(f"> **Tổng số bài viết:** {len(articles)} bài\n")
        f.write(f"> **Nguồn:** [Báo Đầu Tư - baodautu.vn](https://baodautu.vn/)\n\n")
        
        f.write("## 📊 I. Thống Kê Theo Chuyên Mục\n\n")
        f.write("| STT | Chuyên mục | Số lượng bài |\n")
        f.write("| :---: | :--- | :---: |\n")
        for i, (cat, items) in enumerate(sorted_cats, 1):
            f.write(f"| {i} | **{cat}** | {len(items)} bài |\n")
        f.write("\n---\n\n")

        f.write("## 🌟 II. Điểm Tin Tiêu Biểu Theo Từng Chuyên Mục (10 - 15 Tin Nổi Bật)\n\n")
        for cat, items in sorted_cats:
            synth = get_category_synthesis(cat, items)
            f.write(f"### 📌 {cat} ({len(items)} bài)\n\n")
            f.write(f"💡 *{synth['overview']}*\n\n")
            for f_item in synth['featured']:
                pub_str = f_item['pub_date'].strftime('%H:%M %d/%m') if f_item.get('pub_date') else ''
                f.write(f"- [**{f_item.get('title')}**]({f_item.get('url')}) `({pub_str})`\n")
                if f_item.get('summary'):
                    f.write(f"  > {f_item.get('summary')}\n")
            f.write("\n")
        f.write("---\n\n")

        f.write("## 📂 III. Danh Mục Chi Tiết Toàn Bộ Bài Báo\n\n")
        for cat, items in sorted_cats:
            f.write(f"### {cat} ({len(items)} bài)\n\n")
            for item in items:
                pub_time_str = item['pub_date'].strftime('%H:%M %d/%m') if item.get('pub_date') else ''
                f.write(f"- [{item.get('title')}]({item.get('url')}) *({pub_time_str})*\n")
                if item.get('summary'):
                    f.write(f"  - {item.get('summary')}\n")
            f.write("\n")

    # 3. Word (.docx) Export
    docx_path = export_docx_report(articles, output_dir)

    return md_path, json_path, docx_path

def main():
    parser = argparse.ArgumentParser(description="Báo Đầu Tư 24h News Digest Crawler & Word Exporter")
    parser.add_argument('--hours', type=int, default=24, help="Khoảng thời gian bài viết đăng (mặc định: 24h)")
    parser.add_argument('--output-dir', type=str, default="./reports", help="Thư mục xuất báo cáo")
    parser.add_argument('--workers', type=int, default=25, help="Số luồng cào dữ liệu song song")
    parser.add_argument('--send-email', action='store_true', default=False, help="Tự động gửi email báo cáo sau khi hoàn tất")
    args = parser.parse_args()

    articles = crawl_baodautu_news(hours=args.hours, max_workers=args.workers)
    if articles:
        md_file, json_file, docx_file = export_reports(articles, args.output_dir)
        print(f"\n[✓] Thành công! Đã tạo các báo cáo Báo Đầu Tư:")
        print(f"    - Word (.docx): {os.path.abspath(docx_file) if docx_file else 'N/A'}")
        print(f"    - Markdown:     {os.path.abspath(md_file)}")
        print(f"    - JSON:         {os.path.abspath(json_file)}")
        if args.send_email and EMAIL_AVAILABLE:
            send_digest_email(articles, docx_path=docx_file)
    else:
        print("\n[!] Không tìm thấy bài viết nào trong khoảng thời gian yêu cầu.")

if __name__ == '__main__':
    main()
