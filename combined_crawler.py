#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unified Financial & Investment Daily Digest (CafeF & Báo Đầu Tư)
Hợp nhất thu thập tin tức 24h từ cả 2 tờ báo kinh tế hàng đầu:
- CafeF (cafef.vn)
- Báo Đầu Tư (baodautu.vn)
Xuất 1 Báo cáo Word (.docx) duy nhất (Font Times New Roman, size >= 12)
và gửi 1 Email tổng hợp duy nhất mỗi sáng.
"""

import os
import sys
import re
import html
import json
import argparse
import webbrowser
from pathlib import Path
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor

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
from cafef_crawler import crawl_cafef_news
from baodautu_crawler import crawl_baodautu_news
from dashboard_builder import export_combined_dashboard_html
from gemini_analyzer import (
    analyze_articles_with_gemini,
    load_dotenv_file,
    DEFAULT_THINKING_LEVEL,
    VALID_THINKING_LEVELS,
)
from publish_static import publish_dashboard_to_github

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

# 7 Trụ cột chuyên mục chuẩn hóa hợp nhất
STANDARDIZED_CATEGORIES = {
    "Thị trường Chứng khoán & Tài chính - Ngân hàng": {
        "icon": "📈",
        "keywords": ["chứng khoán", "ngân hàng", "tài chính", "bảo hiểm", "cổ tức", "lãi suất", "tín dụng"],
        "overview": "Tổng hợp diễn biến phân hóa dòng tiền trên thị trường chứng khoán, thanh khoản và lãi suất huy động hệ thống ngân hàng, chính sách tín dụng và kết quả kinh doanh quý."
    },
    "Kinh tế Vĩ mô, Đầu tư & Chính sách": {
        "icon": "🏛️",
        "keywords": ["vĩ mô", "đầu tư", "toàn cảnh", "thời sự", "pháp luật", "bền vững", "chính sách", "quốc hội", "fdi", "giải ngân", "cao tốc", "hạ tầng"],
        "overview": "Điểm tin các quyết sách điều hành vĩ mô từ Chính phủ và Quốc hội, tiến độ giải ngân vốn đầu tư công các đại dự án giao thông, thu hút dòng vốn FDI và cam kết hợp tác quốc tế."
    },
    "Bất động sản & Hạ tầng đô thị": {
        "icon": "🏙️",
        "keywords": ["địa ốc", "bất động sản", "nhà ở", "đất đai", "quy hoạch", "đô thị", "chung cư", "khu công nghiệp"],
        "overview": "Cập nhật tiến trình hoàn thiện khung khổ pháp lý đất đai - nhà ở, quy hoạch phân khu các địa phương, nguồn cung nhà ở xã hội và bất động sản khu công nghiệp."
    },
    "Doanh nghiệp & Doanh nhân": {
        "icon": "🏢",
        "keywords": ["doanh nghiệp", "kinh doanh", "doanh nhân", "sức khỏe doanh nghiệp", "thương trường", "sản xuất"],
        "overview": "Ghi nhận chiến lược mở rộng thị trường, chuyển đổi mô hình kinh doanh, thương vụ đầu tư mới và nỗ lực nâng cao năng lực cạnh tranh của các tập đoàn, doanh nghiệp."
    },
    "Kinh tế số & Đổi mới sáng tạo": {
        "icon": "📱",
        "keywords": ["kinh tế số", "công nghệ", "số hóa", "bán dẫn", "ai", "dữ liệu", "an ninh mạng", "khoa học"],
        "overview": "Tập trung vào cuộc đua trí tuệ nhân tạo (AI), ngành công nghiệp vi mạch bán dẫn, chuyển đổi số quy trình quản trị và các tiêu chuẩn bảo mật dữ liệu số."
    },
    "Kinh tế & Tài chính Quốc tế": {
        "icon": "🌐",
        "keywords": ["quốc tế", "thế giới", "toàn cầu", "mỹ", "châu á", "châu âu", "trung quốc", "fed"],
        "overview": "Bao quát các xu hướng địa chính trị, chính sách tiền tệ của các ngân hàng trung ương lớn, biến động giá hàng hóa năng lượng và chuỗi cung ứng toàn cầu."
    },
    "Thị trường Hàng hóa & Tiêu dùng": {
        "icon": "🛍️",
        "keywords": ["thị trường", "tiêu dùng", "hàng hóa", "giá cả", "ô tô", "xe máy", "bán lẻ"],
        "overview": "Diễn biến giá cả các mặt hàng thiết yếu, xu hướng tiêu dùng thông minh và thị trường bán lẻ, phương tiện giao thông trong nước."
    },
    "Khác": {
        "icon": "🗂️",
        "keywords": [],
        "overview": "Các tin tức xã hội, pháp luật, đời sống hoặc ngoài 7 nhóm kinh tế - tài chính chính."
    }
}

# Các cụm từ gây nhiễu cần loại bỏ trước khi đối chiếu từ khóa chuyên ngành
CATEGORY_EXCLUSION_PHRASES = (
    "mũ bảo hiểm",
    "nón bảo hiểm",
    "bảo hiểm xe máy",
    "tai nạn giao thông",
    "an toàn giao thông",
)

# Bản đồ ưu tiên chuyên mục gốc của CafeF & Báo Đầu Tư
SOURCE_CATEGORY_MAP = (
    (("tài chính quốc tế", "kinh tế quốc tế", "kinh tế thế giới", "quốc tế", "thế giới"), "Kinh tế & Tài chính Quốc tế"),
    (("chứng khoán", "tài chính - ngân hàng", "tài chính ngân hàng", "ngân hàng - bảo hiểm", "ngân hàng", "đầu tư tài chính"), "Thị trường Chứng khoán & Tài chính - Ngân hàng"),
    (("bất động sản", "thị trường địa ốc", "địa ốc", "nhà ở"), "Bất động sản & Hạ tầng đô thị"),
    (("kinh tế số", "khoa học và công nghệ", "công nghệ", "chuyển đổi số"), "Kinh tế số & Đổi mới sáng tạo"),
    (("doanh nghiệp", "doanh nhân", "kinh doanh", "sức khỏe doanh nghiệp"), "Doanh nghiệp & Doanh nhân"),
    (("kinh tế vĩ mô", "vĩ mô - đầu tư", "vĩ mô", "thời sự đầu tư", "toàn cảnh đầu tư", "đầu tư công", "phát triển bền vững"), "Kinh tế Vĩ mô, Đầu tư & Chính sách"),
    (("thị trường", "tiêu dùng", "hàng hóa", "ô tô", "xe máy"), "Thị trường Hàng hóa & Tiêu dùng"),
)

# Từ khóa nguyên cụm (khớp ranh giới từ Unicode, tránh dính chuỗi con)
TITLE_PHRASE_RULES = (
    (
        "Thị trường Chứng khoán & Tài chính - Ngân hàng",
        ("chứng khoán", "cổ phiếu", "vn-index", "hnx-index", "ngân hàng", "nhnn", "lãi suất", "tín dụng", "trái phiếu", "tỷ giá", "ngoại hối", "cổ tức", "bảo hiểm nhân thọ", "bảo hiểm phi nhân thọ", "bảo hiểm"),
    ),
    (
        "Kinh tế Vĩ mô, Đầu tư & Chính sách",
        ("vĩ mô", "gdp", "cpi", "lạm phát", "đầu tư công", "giải ngân", "vốn fdi", "fdi", "đầu tư nước ngoài", "cao tốc", "sân bay long thành", "đường sắt tốc độ cao", "ngân sách", "quốc hội", "nghị quyết", "nghị định", "chính sách tài khóa", "xuất nhập khẩu", "kim ngạch"),
    ),
    (
        "Bất động sản & Hạ tầng đô thị",
        ("bất động sản", "địa ốc", "nhà ở xã hội", "chung cư", "đất đai", "đấu giá đất", "khu công nghiệp", "khu đô thị", "quy hoạch đô thị"),
    ),
    (
        "Kinh tế số & Đổi mới sáng tạo",
        ("kinh tế số", "trí tuệ nhân tạo", "bán dẫn", "vi mạch", "an ninh mạng", "chuyển đổi số", "dữ liệu số", "công nghệ cao", "ai", "fintech"),
    ),
    (
        "Kinh tế & Tài chính Quốc tế",
        ("fed", "ecb", "boj", "wall street", "phố wall", "thuế quan", "địa chính trị", "kinh tế mỹ", "kinh tế trung quốc", "châu âu", "toàn cầu", "quốc tế", "thế giới"),
    ),
    (
        "Doanh nghiệp & Doanh nhân",
        ("doanh nghiệp", "doanh nhân", "tập đoàn", "lợi nhuận", "doanh thu", "m&a", "thương vụ", "khởi nghiệp", "xuất khẩu", "nhà máy", "sản xuất", "vinfast", "vingroup", "hòa phát", "fpt"),
    ),
    (
        "Thị trường Hàng hóa & Tiêu dùng",
        ("giá vàng", "giá dầu", "giá xăng", "vàng sjc", "bán lẻ", "tiêu dùng", "thị trường hàng hóa", "ô tô", "xe máy", "xe điện", "nông sản", "cà phê", "gạo"),
    ),
)


def _strip_exclusion_phrases(text_lower):
    cleaned = text_lower
    for phrase in CATEGORY_EXCLUSION_PHRASES:
        cleaned = re.sub(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', ' ', cleaned)
    return cleaned


def _has_phrase(text_lower, phrase):
    return re.search(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', text_lower) is not None


def map_to_standard_category(cat_name, title=""):
    """
    Phân loại bài viết vào 7 nhóm trụ cột hoặc 'Khác':
    1. Ưu tiên chuyên mục gốc của báo (CafeF / Báo Đầu Tư).
    2. Nếu chuyên mục gốc chung chung (VD: Thời sự, Pháp luật, Xã hội, rỗng),
       xét từ khóa nguyên cụm trên tiêu đề sau khi loại trừ cụm gây nhiễu ('mũ bảo hiểm', ...).
    3. Không khớp từ khóa kinh tế/tài chính nào -> đưa vào nhóm 'Khác'.
    """
    cat_low = (cat_name or "").strip().lower()
    title_low = _strip_exclusion_phrases((title or "").strip().lower())

    # 1. Kiểm tra chuyên mục gốc trước (nếu là chuyên mục kinh tế/tài chính rõ ràng)
    if cat_low:
        for cat_aliases, std_cat in SOURCE_CATEGORY_MAP:
            if any(_has_phrase(cat_low, alias) for alias in cat_aliases):
                # Nếu chuyên mục gốc là "Thị trường" nhưng tiêu đề rõ ràng về chứng khoán/BĐS/vĩ mô, ưu tiên tiêu đề
                if std_cat == "Thị trường Hàng hóa & Tiêu dùng":
                    for target_cat, phrases in TITLE_PHRASE_RULES[:3]:
                        if any(_has_phrase(title_low, p) for p in phrases):
                            return target_cat
                return std_cat

    # 2. Xét từ khóa nguyên cụm trên tiêu đề (đã loại cụm nhiễu)
    if title_low:
        for std_cat, phrases in TITLE_PHRASE_RULES:
            if any(_has_phrase(title_low, p) for p in phrases):
                return std_cat

    # 3. Không khớp lĩnh vực kinh tế - tài chính -> nhóm Khác (thay vì đổ vào Vĩ mô)
    return "Khác"

def crawl_and_combine_all(hours=24):
    """Cào dữ liệu song song từ cả CafeF và Báo Đầu Tư, chuẩn hóa và gắn nhãn nguồn"""
    print("="*65)
    print(f"[*] BẮT ĐẦU THU THẬP TỔNG HỢP CAFEF VÀ BÁO ĐẦU TƯ ({hours} GIỜ QUA)")
    print("="*65)

    cafef_articles = []
    baodautu_articles = []

    with ThreadPoolExecutor(max_workers=2) as executor:
        f_cafef = executor.submit(crawl_cafef_news, hours=hours, max_workers=25)
        f_baodautu = executor.submit(crawl_baodautu_news, hours=hours, max_workers=25)

        try:
            cafef_articles = f_cafef.result()
        except Exception as e:
            print(f"[!] Lỗi khi cào CafeF: {e}")

        try:
            baodautu_articles = f_baodautu.result()
        except Exception as e:
            print(f"[!] Lỗi khi cào Báo Đầu Tư: {e}")

    # Gắn thẻ nguồn rõ ràng cho từng bài
    for a in cafef_articles:
        a['source'] = 'CafeF'
        a['std_category'] = map_to_standard_category(a.get('category', ''), a.get('title', ''))

    for a in baodautu_articles:
        a['source'] = 'Báo Đầu Tư'
        a['std_category'] = map_to_standard_category(a.get('category', ''), a.get('title', ''))

    all_articles = cafef_articles + baodautu_articles
    
    # Sắp xếp bài viết theo thời gian mới nhất
    all_articles.sort(key=lambda x: x.get('pub_date') or datetime.min.replace(tzinfo=VN_TZ), reverse=True)

    print("\n" + "="*65)
    print(f"[✓] TỔNG KẾT DỮ LIỆU THU THẬP:")
    print(f"    - Nguồn CafeF:       {len(cafef_articles)} bài")
    print(f"    - Nguồn Báo Đầu Tư:  {len(baodautu_articles)} bài")
    print(f"    - Tổng hợp chung:    {len(all_articles)} bài viết")
    print("="*65 + "\n")

    return all_articles, len(cafef_articles), len(baodautu_articles)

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

def export_combined_docx(articles, cafef_count, baodautu_count, output_dir):
    """Xuất file Word Hợp nhất: Font Times New Roman, cỡ chữ tối thiểu 12"""
    if not DOCX_AVAILABLE:
        return None

    now = datetime.now(VN_TZ)
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H%M%S')
    docx_path = os.path.join(output_dir, f"combined_digest_{date_str}_{time_str}.docx")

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

    # Tiêu đề chính
    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_before = Pt(0)
    title_p.paragraph_format.space_after = Pt(4)
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run_t = title_p.add_run("BÁO CÁO TỔNG HỢP TIN TỨC KINH TẾ & ĐẦU TƯ 24 GIỜ QUA")
    run_t.font.name = "Times New Roman"
    run_t.font.size = Pt(18)
    run_t.font.bold = True
    run_t.font.color.rgb = RGBColor(15, 76, 129)

    # Subtitle
    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_p.paragraph_format.space_after = Pt(16)
    run_sub = sub_p.add_run(f"Thời gian: {now.strftime('%d/%m/%Y %H:%M:%S')}  |  Nguồn: CafeF ({cafef_count} bài) & Báo Đầu Tư ({baodautu_count} bài)  |  Tổng: {len(articles)} bài")
    run_sub.font.name = "Times New Roman"
    run_sub.font.size = Pt(12)
    run_sub.font.italic = True
    run_sub.font.color.rgb = RGBColor(108, 117, 125)

    # Nhóm theo 7 trụ cột
    grouped = {}
    for cat in STANDARDIZED_CATEGORIES:
        grouped[cat] = []
    for a in articles:
        cat = a.get('std_category') or "Kinh tế Vĩ mô, Đầu tư & Chính sách"
        grouped.setdefault(cat, []).append(a)

    # I. BẢNG THỐNG KÊ
    h1 = doc.add_heading(level=1)
    h1.paragraph_format.space_before = Pt(14)
    h1.paragraph_format.space_after = Pt(6)
    r1 = h1.add_run("I. BẢNG THỐNG KÊ SỐ LƯỢNG TIN THEO LĨNH VỰC TRỌNG TÂM")
    r1.font.name = "Times New Roman"
    r1.font.size = Pt(15)
    r1.font.bold = True
    r1.font.color.rgb = RGBColor(15, 76, 129)

    table = doc.add_table(rows=1, cols=4)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    hdr_cells = table.rows[0].cells
    hdr_cells[0].text = "STT"
    hdr_cells[1].text = "Lĩnh vực kinh tế trọng tâm"
    hdr_cells[2].text = "CafeF"
    hdr_cells[3].text = "Báo Đầu Tư"
    
    widths = [Inches(0.6), Inches(3.6), Inches(1.1), Inches(1.2)]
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

    idx = 1
    for cat, items in grouped.items():
        if not items:
            continue
        row_cells = table.add_row().cells
        for i, w in enumerate(widths):
            row_cells[i].width = w

        c_count = sum(1 for x in items if x.get('source') == 'CafeF')
        b_count = sum(1 for x in items if x.get('source') == 'Báo Đầu Tư')

        row_cells[0].text = str(idx)
        row_cells[0].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        row_cells[1].text = cat
        row_cells[2].text = f"{c_count} bài"
        row_cells[2].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        row_cells[3].text = f"{b_count} bài"
        row_cells[3].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER

        if idx % 2 == 0:
            for cell in row_cells:
                shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="F2F5F8"/>')
                cell._tc.get_or_add_tcPr().append(shading)

        for cell in row_cells:
            for r in cell.paragraphs[0].runs:
                r.font.name = "Times New Roman"
                r.font.size = Pt(12)
        idx += 1

    doc.add_paragraph().paragraph_format.space_after = Pt(10)

    # II. ĐIỂM TIN TIÊU BIỂU (5 - 10 TIN NỔI BẬT MỖI MỤC)
    h2 = doc.add_heading(level=1)
    h2.paragraph_format.space_before = Pt(16)
    h2.paragraph_format.space_after = Pt(8)
    r2 = h2.add_run("II. ĐIỂM TIN TIÊU BIỂU THEO LĨNH VỰC (5 - 10 TIN NỔI BẬT)")
    r2.font.name = "Times New Roman"
    r2.font.size = Pt(15)
    r2.font.bold = True
    r2.font.color.rgb = RGBColor(15, 76, 129)

    desc_p = doc.add_paragraph()
    desc_p.paragraph_format.space_after = Pt(10)
    desc_run = desc_p.add_run("Tuyển chọn 5–10 tin bài cốt lõi nhất trong 24 giờ qua từ cả CafeF và Báo Đầu Tư:")
    desc_run.font.name = "Times New Roman"
    desc_run.font.italic = True
    desc_run.font.size = Pt(12)

    for cat, items in grouped.items():
        if not items:
            continue
        
        info = STANDARDIZED_CATEGORIES.get(cat, {"icon": "📌", "overview": ""})
        icon = info.get("icon", "📌")
        overview = info.get("overview", "")

        # Chọn 5 - 10 tin tiêu biểu
        valid_items = [i for i in items if i.get('summary') and len(i.get('summary', '')) > 20]
        if not valid_items:
            valid_items = items
        limit = min(10, len(valid_items))
        featured = valid_items[:limit]

        h_cat = doc.add_heading(level=2)
        h_cat.paragraph_format.space_before = Pt(12)
        h_cat.paragraph_format.space_after = Pt(4)
        rcat = h_cat.add_run(f"{icon} {cat} ({len(items)} bài • Tuyển chọn {len(featured)} tin)")
        rcat.font.name = "Times New Roman"
        rcat.font.size = Pt(14)
        rcat.font.bold = True
        rcat.font.color.rgb = RGBColor(27, 85, 155)

        box_p = doc.add_paragraph()
        box_p.paragraph_format.left_indent = Inches(0.2)
        box_p.paragraph_format.space_after = Pt(6)
        r_box_title = box_p.add_run("Tóm lược: ")
        r_box_title.font.name = "Times New Roman"
        r_box_title.font.bold = True
        r_box_title.font.size = Pt(12)

        r_box_text = box_p.add_run(overview)
        r_box_text.font.name = "Times New Roman"
        r_box_text.font.size = Pt(12)
        r_box_text.font.italic = True

        for f_item in featured:
            f_p = doc.add_paragraph()
            f_p.paragraph_format.left_indent = Inches(0.25)
            f_p.paragraph_format.space_after = Pt(4)

            # Bullet & Nhãn Nguồn
            source_tag = f"[{f_item.get('source', '')}] "
            r_tag = f_p.add_run(f"• {source_tag}")
            r_tag.font.name = "Times New Roman"
            r_tag.font.size = Pt(12)
            r_tag.font.bold = True
            r_tag.font.color.rgb = RGBColor(15, 76, 129) if f_item.get('source') == 'CafeF' else RGBColor(192, 41, 43)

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
    r3 = h3.add_run("III. DANH MỤC CHI TIẾT TOÀN BỘ BÀI VIẾT (CAFEF & BÁO ĐẦU TƯ)")
    r3.font.name = "Times New Roman"
    r3.font.size = Pt(15)
    r3.font.bold = True
    r3.font.color.rgb = RGBColor(15, 76, 129)

    for cat, items in grouped.items():
        if not items:
            continue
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

            src_tag = f"- [{item.get('source')}] "
            bullet_r = p_art.add_run(src_tag)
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

def build_combined_html_email(articles, cafef_count, baodautu_count, date_str, dashboard_filename=None, docx_filename=None, ai_analysis=None):
    """Xây dựng 1 Email duy nhất tổng hợp cả CafeF & Báo Đầu Tư"""
    total = len(articles)
    grouped = {}
    for cat in STANDARDIZED_CATEGORIES:
        grouped[cat] = []
    for a in articles:
        cat = a.get('std_category') or "Kinh tế Vĩ mô, Đầu tư & Chính sách"
        grouped.setdefault(cat, []).append(a)

    # Khối Tóm tắt điều hành AI (nếu có)
    ai_email_html = ""
    if ai_analysis and isinstance(ai_analysis, dict) and (ai_analysis.get("executive_summary") or ai_analysis.get("focus_deep_dives")):
        exec_text = html.escape(ai_analysis.get("executive_summary", ""))
        sentiment = ai_analysis.get("market_sentiment") or {}
        sentiment_line = ""
        if isinstance(sentiment, dict) and sentiment.get("label"):
            s_lbl = html.escape(str(sentiment.get("label")))
            s_rsn = html.escape(str(sentiment.get("reason") or ""))
            sentiment_line = (
                f'<p style="margin:6px 0 0 0; font-family:\'Times New Roman\', Times, serif; font-size:14px; color:#0f4c81;">'
                f'<strong>Tâm lý 24h:</strong> {s_lbl}' + (f' — {s_rsn}' if s_rsn else '') + '</p>'
            )

        focus_blocks = ""
        for fd in ai_analysis.get("focus_deep_dives") or []:
            f_title = html.escape(f"{fd.get('icon', '🎯')} {fd.get('title', '')}")
            f_ov = html.escape(str(fd.get("overview") or ""))
            f_watch = html.escape(str(fd.get("watchlist") or ""))
            if f_ov:
                focus_blocks += (
                    f'<div style="margin-top:10px; padding:10px 12px; background-color:#ffffff; border:1px solid #cbd5e1; border-radius:6px;">'
                    f'<div style="font-family:\'Times New Roman\', Times, serif; font-size:14px; font-weight:bold; color:#0f4c81;">{f_title}</div>'
                    f'<p style="margin:4px 0 0 0; font-family:\'Times New Roman\', Times, serif; font-size:14px; color:#1a202c; line-height:1.55;">{f_ov}</p>'
                    + (f'<p style="margin:4px 0 0 0; font-family:\'Times New Roman\', Times, serif; font-size:13px; color:#92400e;"><strong>Cần theo dõi:</strong> {f_watch}</p>' if f_watch else '')
                    + '</div>'
                )

        takeaways = [] if focus_blocks else (ai_analysis.get("key_takeaways") or [])
        takeaways_li = "".join(
            f'<li style="margin-bottom:4px;">{html.escape(str(t))}</li>' for t in takeaways
        )
        takeaways_ul = (
            f'<ul style="margin:8px 0 0 0; padding-left:18px; font-family:\'Times New Roman\', Times, serif; font-size:14px; color:#2d3748; line-height:1.55;">{takeaways_li}</ul>'
            if takeaways_li else ""
        )
        ai_email_html = f"""
        <div style="margin-bottom:22px; padding:16px 18px; background-color:#f0f9ff; border-left:4px solid #0f4c81; border-radius:6px;">
            <div style="font-family:'Times New Roman', Times, serif; font-size:16px; font-weight:bold; color:#0f4c81; margin-bottom:6px;">
                ✨ BẢN TIN PHÂN TÍCH CHUYÊN SÂU AI ({html.escape(str(ai_analysis.get('model', 'gemma-4-E4B')))})
            </div>
            {f'<p style="margin:0; font-family:\'Times New Roman\', Times, serif; font-size:15px; color:#1a202c; line-height:1.6;">{exec_text}</p>' if exec_text else ''}
            {sentiment_line}
            {focus_blocks}
            {takeaways_ul}
        </div>
        """

    # Thống kê nhanh theo nhãn
    badges_html = f"""
    <span style="display:inline-block; font-family:'Times New Roman', Times, serif; background-color:#e2e8f0; color:#1a202c; padding:6px 14px; margin:4px 3px; border-radius:16px; font-size:14px; font-weight:bold;">
        📊 Tổng: {total} bài
    </span>
    <span style="display:inline-block; font-family:'Times New Roman', Times, serif; background-color:#ebf8ff; color:#2b6cb0; padding:6px 14px; margin:4px 3px; border-radius:16px; font-size:14px; font-weight:bold;">
        🔵 CafeF: {cafef_count} bài
    </span>
    <span style="display:inline-block; font-family:'Times New Roman', Times, serif; background-color:#feebc8; color:#c05621; padding:6px 14px; margin:4px 3px; border-radius:16px; font-size:14px; font-weight:bold;">
        🔴 Báo Đầu Tư: {baodautu_count} bài
    </span>
    """

    sections_html = ""
    for cat, items in grouped.items():
        if not items:
            continue
        info = STANDARDIZED_CATEGORIES.get(cat, {"icon": "📌", "overview": ""})
        icon = info.get("icon", "📌")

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
            source = item.get('source', '')
            tag_color = "#0f4c81" if source == "CafeF" else "#c0292b"
            bg_tag = "#ebf8ff" if source == "CafeF" else "#fff5f5"

            pub_str = ""
            if item.get('pub_date'):
                if isinstance(item['pub_date'], str):
                    pub_str = item['pub_date'][:16]
                else:
                    pub_str = item['pub_date'].strftime('%H:%M %d/%m')

            time_badge = f'<span style="font-family:\'Times New Roman\', Times, serif; font-size:13px; color:#4a5568; background:#edf2f7; padding:2px 8px; border-radius:4px; margin-left:8px; font-style:italic;">{pub_str}</span>' if pub_str else ""
            summary_p = f'<p style="margin:5px 0 0 0; font-family:\'Times New Roman\', Times, serif; font-size:15px; color:#2d3748; line-height:1.6; font-style:italic;">{summary}</p>' if summary else ""

            items_html += f"""
            <div style="margin-bottom:14px; padding:12px 16px; background-color:#ffffff; border-left:4px solid {tag_color}; border-radius:4px; box-shadow:0 1px 4px rgba(0,0,0,0.05);">
                <div style="line-height:1.4;">
                    <span style="display:inline-block; font-family:'Times New Roman', Times, serif; font-size:12px; font-weight:bold; color:{tag_color}; background:{bg_tag}; padding:2px 8px; border-radius:4px; margin-right:6px;">{source}</span>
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
                {icon} {cat} <span style="font-size:14px; font-weight:normal; color:#4a5568;">({len(items)} bài • Tuyển chọn {len(featured)} tin nổi bật)</span>
            </div>
            {items_html}
        </div>
        """

    dash_name = dashboard_filename or "combined_dashboard.html"

    html_doc = f"""
    <!DOCTYPE html>
    <html lang="vi">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Bản Tin Kinh Tế & Đầu Tư 24h</title>
    </head>
    <body style="font-family:'Times New Roman', Times, serif; background-color:#f4f7f9; margin:0; padding:16px; color:#1a202c; font-size:15px;">
        <table align="center" border="0" cellpadding="0" cellspacing="0" width="100%" style="max-width:750px; background-color:#ffffff; border-radius:8px; overflow:hidden; box-shadow:0 4px 12px rgba(0,0,0,0.08);">
            <!-- HEADER -->
            <tr>
                <td style="background:linear-gradient(135deg, #0f4c81 0%, #1e6091 100%); padding:28px 24px; text-align:center; color:#ffffff;">
                    <h1 style="margin:0 0 8px 0; font-family:'Times New Roman', Times, serif; font-size:24px; font-weight:bold; letter-spacing:0.5px;">📰 BẢN TIN TỔNG HỢP KINH TẾ & ĐẦU TƯ 24H</h1>
                    <p style="margin:0; font-family:'Times New Roman', Times, serif; font-size:15px; opacity:0.95;">
                        Ngày {date_str} • Báo cáo chung hợp nhất từ <strong>CafeF</strong> và <strong>Báo Đầu Tư</strong>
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

                    {ai_email_html}

                    <!-- FEATURED SECTIONS -->
                    {sections_html}

                    <!-- ATTACHMENT NOTICE -->
                    <div style="margin-top:28px; padding:18px 20px; background-color:#eff6ff; border-radius:8px; border:1px solid #bfdbfe; text-align:center;">
                        <span style="font-size:26px;">📊</span>
                        <div style="font-family:'Times New Roman', Times, serif; font-size:16px; color:#1e40af; font-weight:bold; margin-top:6px;">
                            Báo cáo Dashboard HTML tương tác đã được đính kèm: <u>{dash_name}</u>
                        </div>
                        <p style="margin:6px 0 0 0; font-family:'Times New Roman', Times, serif; font-size:14px; color:#3b82f6; line-height:1.5;">
                            Tải về và mở trực tiếp trên mọi trình duyệt (Chrome, Safari, Edge, điện thoại...) không cần cài Word. Hỗ trợ tìm kiếm nhanh, lọc theo từng báo, lọc 7 lĩnh vực và chuyển đổi giao diện sáng/tối.
                        </p>
                    </div>
                </td>
            </tr>

            <!-- FOOTER -->
            <tr>
                <td style="background-color:#f8fafc; padding:18px 24px; text-align:center; border-top:1px solid #e2e8f0; font-family:'Times New Roman', Times, serif; font-size:14px; color:#718096;">
                    Báo cáo được tổng hợp tự động bởi <strong>Antigravity AI Assistant</strong> • Nguồn: <a href="https://cafef.vn" target="_blank" style="color:#0f4c81; font-weight:bold; text-decoration:none;">CafeF.vn</a> & <a href="https://baodautu.vn" target="_blank" style="color:#c0292b; font-weight:bold; text-decoration:none;">Báo Đầu Tư</a>
                </td>
            </tr>
        </table>
    </body>
    </html>
    """
    return html_doc

def export_reports(articles, cafef_count, baodautu_count, output_dir, export_docx=False, ai_analysis=None, crawl_meta=None):
    """Xuất báo cáo chung: JSON, Markdown và Dashboard HTML tương tác (thay thế Word)"""
    os.makedirs(output_dir, exist_ok=True)
    now = datetime.now(VN_TZ)
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H%M%S')

    # 1. JSON
    json_path = os.path.join(output_dir, f"combined_digest_{date_str}_{time_str}.json")
    json_data = []
    for a in articles:
        json_data.append({
            'source': a.get('source'),
            'title': a.get('title'),
            'std_category': a.get('std_category'),
            'original_category': a.get('category'),
            'summary': a.get('summary'),
            'url': a.get('url'),
            'pub_date': a.get('pub_date').isoformat() if a.get('pub_date') else None
        })
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(json_data, f, ensure_ascii=False, indent=2)

    # 2. Markdown
    md_path = os.path.join(output_dir, f"combined_digest_{date_str}_{time_str}.md")
    grouped = {}
    for cat in STANDARDIZED_CATEGORIES:
        grouped[cat] = []
    for a in articles:
        cat = a.get('std_category') or "Kinh tế Vĩ mô, Đầu tư & Chính sách"
        grouped.setdefault(cat, []).append(a)

    with open(md_path, 'w', encoding='utf-8') as f:
        f.write(f"# 📰 Báo Cáo Tổng Hợp Tin Tức Kinh Tế & Đầu Tư 24 Giờ Qua (CafeF & Báo Đầu Tư)\n\n")
        f.write(f"> **Thời gian tạo:** {now.strftime('%d/%m/%Y %H:%M:%S')} (Giờ Hà Nội)\n")
        f.write(f"> **Tổng số bài viết:** {len(articles)} bài (CafeF: {cafef_count} bài | Báo Đầu Tư: {baodautu_count} bài)\n")
        f.write(f"> **Nguồn:** [CafeF.vn](https://cafef.vn/) & [baodautu.vn](https://baodautu.vn/)\n\n")

        if ai_analysis and ai_analysis.get("executive_summary"):
            f.write(f"## ✨ Tóm Tắt & Điểm Nhấn AI ({ai_analysis.get('model', 'gemini-4-hydrogen')})\n\n")
            f.write(f"{ai_analysis.get('executive_summary')}\n\n")
            for tk in ai_analysis.get("key_takeaways") or []:
                f.write(f"- {tk}\n")
            if ai_analysis.get("top_stories"):
                f.write("\n### 🔥 Top Tin Quan Trọng Nhất\n\n")
                for st in ai_analysis["top_stories"]:
                    f.write(f"- **[{st.get('source')}]** [{st.get('title')}]({st.get('url')}): {st.get('reason')}\n")
            f.write("\n---\n\n")

        f.write("## 📊 I. Thống Kê Theo Lĩnh Vực Trọng Tâm\n\n")
        f.write("| STT | Lĩnh vực | CafeF | Báo Đầu Tư | Tổng cộng |\n")
        f.write("| :---: | :--- | :---: | :---: | :---: |\n")
        idx = 1
        for cat, items in grouped.items():
            if not items:
                continue
            c_cnt = sum(1 for x in items if x.get('source') == 'CafeF')
            b_cnt = sum(1 for x in items if x.get('source') == 'Báo Đầu Tư')
            f.write(f"| {idx} | **{cat}** | {c_cnt} bài | {b_cnt} bài | **{len(items)} bài** |\n")
            idx += 1
        f.write("\n---\n\n")

        f.write("## 🌟 II. Điểm Tin Tiêu Biểu Theo Lĩnh Vực (5 - 10 Tin Nổi Bật)\n\n")
        ai_sector_insights = (ai_analysis or {}).get("sector_insights") or {}
        for cat, items in grouped.items():
            if not items:
                continue
            info = STANDARDIZED_CATEGORIES.get(cat, {"icon": "📌", "overview": ""})
            valid = [i for i in items if i.get('summary') and len(i.get('summary', '')) > 20]
            if not valid:
                valid = items
            limit = min(10, len(valid))
            featured = valid[:limit]

            f.write(f"### {info.get('icon', '📌')} {cat} ({len(items)} bài • Tuyển chọn {len(featured)} tin)\n\n")
            overview_txt = ai_sector_insights.get(cat) or info.get('overview', '')
            f.write(f"💡 *{overview_txt}*\n\n")
            for f_item in featured:
                pub_str = f_item['pub_date'].strftime('%H:%M %d/%m') if f_item.get('pub_date') else ''
                src = f"[{f_item.get('source')}]"
                f.write(f"- **{src}** [**{f_item.get('title')}**]({f_item.get('url')}) `({pub_str})`\n")
                if f_item.get('summary'):
                    f.write(f"  > {f_item.get('summary')}\n")
            f.write("\n")
        f.write("---\n\n")

        f.write("## 📂 III. Danh Mục Chi Tiết Toàn Bộ Bài Viết\n\n")
        for cat, items in grouped.items():
            if not items:
                continue
            f.write(f"### {cat} ({len(items)} bài)\n\n")
            for item in items:
                pub_time_str = item['pub_date'].strftime('%H:%M %d/%m') if item.get('pub_date') else ''
                src = f"[{item.get('source')}]"
                f.write(f"- {src} [{item.get('title')}]({item.get('url')}) *({pub_time_str})*\n")
                if item.get('summary'):
                    f.write(f"  - {item.get('summary')}\n")
            f.write("\n")

    # 3. HTML Dashboard (Định dạng chính thay thế Word)
    dashboard_path = export_combined_dashboard_html(
        articles,
        cafef_count,
        baodautu_count,
        output_dir,
        ai_analysis=ai_analysis,
        crawl_meta=crawl_meta,
    )

    # 4. Word (.docx) tùy chọn nếu người dùng yêu cầu
    docx_path = export_combined_docx(articles, cafef_count, baodautu_count, output_dir) if export_docx else None

    return md_path, json_path, dashboard_path, docx_path

def send_combined_email(articles, cafef_count, baodautu_count, dashboard_path=None, docx_path=None, ai_analysis=None):
    """Gửi email hợp nhất đính kèm Dashboard HTML tương tác"""
    from email_sender import load_email_config, smtplib, MIMEMultipart, MIMEText, MIMEBase, encoders

    config = load_email_config()
    if not config:
        print("[!] Không tìm thấy cấu hình email.")
        return False

    sender = config.get("sender_email")
    raw_recipient = config.get("recipient_email")
    app_pwd = config.get("app_password", "").strip()
    smtp_server = config.get("smtp_server", "smtp.gmail.com")
    smtp_port = config.get("smtp_port", 587)

    # Xử lý danh sách nhiều email nhận (phân cách bằng dấu phẩy, chấm phẩy hoặc mảng list)
    if isinstance(raw_recipient, list):
        recipient_list = [str(r).strip() for r in raw_recipient if str(r).strip()]
    elif isinstance(raw_recipient, str):
        recipient_list = [r.strip() for r in re.split(r'[,;\n\r]+', raw_recipient) if r.strip()]
    else:
        recipient_list = [str(raw_recipient).strip()] if raw_recipient else []

    if not recipient_list:
        print("[!] Không tìm thấy địa chỉ email người nhận (recipient_email).")
        return False

    recipient_str = ", ".join(recipient_list)

    if not app_pwd:
        print("[!] Chưa có App Password để gửi mail.")
        return False

    now = datetime.now(VN_TZ)
    date_str = now.strftime('%d/%m/%Y')

    msg = MIMEMultipart('mixed')
    msg['Subject'] = f"📊 [Daily Dashboard] Tổng hợp Tin tức Kinh tế & Đầu tư 24h (CafeF & Báo Đầu Tư) - {date_str}"
    msg['From'] = f"Dashboard Kinh tế & Đầu tư 24h <{sender}>"
    msg['To'] = recipient_str

    # Tên file đính kèm
    dash_filename = os.path.basename(dashboard_path) if dashboard_path else None
    docx_filename = os.path.basename(docx_path) if docx_path else None

    # HTML body
    html_content = build_combined_html_email(
        articles,
        cafef_count,
        baodautu_count,
        date_str,
        dashboard_filename=dash_filename,
        docx_filename=docx_filename,
        ai_analysis=ai_analysis,
    )
    part_html = MIMEText(html_content, 'html', 'utf-8')
    msg.attach(part_html)

    # Đính kèm Dashboard HTML tương tác (thay thế Word)
    if dashboard_path and os.path.exists(dashboard_path):
        try:
            with open(dashboard_path, 'rb') as f:
                part_file = MIMEBase('text', 'html')
                part_file.set_payload(f.read())
            encoders.encode_base64(part_file)
            part_file.add_header('Content-Disposition', f'attachment; filename="{dash_filename}"')
            msg.attach(part_file)
            print(f"[*] Đã đính kèm tệp Dashboard HTML tương tác: {dash_filename}")
        except Exception as e:
            print(f"[!] Lỗi khi đính kèm Dashboard HTML: {e}")

    # Đính kèm file docx nếu có
    if docx_path and os.path.exists(docx_path):
        try:
            with open(docx_path, 'rb') as f:
                part_file = MIMEBase('application', 'vnd.openxmlformats-officedocument.wordprocessingml.document')
                part_file.set_payload(f.read())
            encoders.encode_base64(part_file)
            part_file.add_header('Content-Disposition', f'attachment; filename="{docx_filename}"')
            msg.attach(part_file)
            print(f"[*] Đã đính kèm tệp báo cáo Word: {docx_filename}")
        except Exception as e:
            print(f"[!] Lỗi khi đính kèm file Word: {e}")

    import ssl
    import time

    ssl_context = ssl.create_default_context()
    attempts = []
    if smtp_port == 465:
        attempts = [("SSL", 465), ("STARTTLS", 587)]
    else:
        attempts = [("STARTTLS", smtp_port), ("SSL", 465)]

    print(f"[*] Đang gửi email hợp nhất tới ({len(recipient_list)} người nhận): {recipient_str}...")
    last_error = None

    for mode, port in attempts:
        for retry in range(1, 3):
            step = "connect"
            try:
                print(f"[*] Thử kết nối SMTP ({mode} {smtp_server}:{port}, lần {retry}/2)...")
                if mode == "SSL":
                    with smtplib.SMTP_SSL(smtp_server, port, timeout=30, context=ssl_context) as server:
                        step = "ehlo"
                        server.ehlo()
                        step = "login"
                        server.login(sender, app_pwd)
                        step = "send_message"
                        server.send_message(msg, to_addrs=recipient_list)
                else:
                    with smtplib.SMTP(smtp_server, port, timeout=30) as server:
                        step = "ehlo"
                        server.ehlo()
                        step = "starttls"
                        server.starttls(context=ssl_context)
                        step = "ehlo_after_tls"
                        server.ehlo()
                        step = "login"
                        server.login(sender, app_pwd)
                        step = "send_message"
                        server.send_message(msg, to_addrs=recipient_list)
                print(f"[✓] GỬI EMAIL BÁO CÁO HỢP NHẤT THÀNH CÔNG ({mode}:{port}) đến ({len(recipient_list)} người nhận): {recipient_str}")
                return True
            except smtplib.SMTPAuthenticationError as e:
                print(f"[!] Lỗi xác thực SMTP tại bước '{step}' ({mode}:{port}): {type(e).__name__}: {e}")
                return False
            except Exception as e:
                last_error = e
                print(f"[!] Lỗi gửi email tại bước '{step}' ({mode}:{port}, lần {retry}/2): {type(e).__name__}: {e}")
                if retry < 2:
                    time.sleep(3)

    print(f"[!] Gửi email thất bại sau tất cả các lần thử. Lỗi cuối: {type(last_error).__name__}: {last_error}")
    return False


def open_dashboard_in_browser(file_path):
    """Mở file Dashboard HTML trên trình duyệt mặc định (bỏ qua an toàn trên máy chủ Linux headless)."""
    if not file_path or not os.path.exists(file_path):
        return False

    abs_path = Path(file_path).resolve()
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print(f"[*] Môi trường Linux không có giao diện (headless) -> Bỏ qua mở trình duyệt. File sẵn sàng tại: {abs_path}")
        return False

    try:
        uri = abs_path.as_uri()
        opened = webbrowser.open(uri)
        if opened:
            print(f"[✓] Đã mở Dashboard trên trình duyệt: {uri}")
        else:
            print(f"[*] Không thể tự mở trình duyệt, anh mở thủ công tại: {abs_path}")
        return opened
    except Exception as e:
        print(f"[!] Không thể mở trình duyệt ({e}). File sẵn sàng tại: {abs_path}")
        return False


def main():
    load_dotenv_file()

    parser = argparse.ArgumentParser(description="Unified Daily Digest Dashboard: CafeF & Báo Đầu Tư")
    parser.add_argument('--hours', type=int, default=24, help="Khoảng thời gian (mặc định: 24h)")
    parser.add_argument('--output-dir', type=str, default="./reports", help="Thư mục xuất báo cáo")
    parser.add_argument('--send-email', action='store_true', default=False, help="Gửi email báo cáo hợp nhất")
    parser.add_argument('--export-docx', action='store_true', default=False, help="Xuất thêm file Word .docx (mặc định đã xuất Dashboard HTML)")
    parser.add_argument(
        '--thinking-level',
        type=str,
        choices=list(VALID_THINKING_LEVELS),
        default=os.environ.get("GEMINI_THINKING_LEVEL", DEFAULT_THINKING_LEVEL),
        help="Mức suy luận của Gemini gemini-4-hydrogen: low hoặc medium (mặc định: medium)"
    )
    parser.add_argument('--no-ai', action='store_true', default=False, help="Tắt bước phân tích Gemini, chạy thuần crawler")
    parser.add_argument('--open', dest='open_browser', action='store_true', default=False, help="Tự động mở reports/latest_dashboard.html trên trình duyệt sau khi chạy xong")
    parser.add_argument('--publish-github', action='store_true', default=False, help="Đẩy reports/latest_dashboard.html thành index.html lên nhánh publish trên GitHub (cho Render Static Site / GitHub Pages)")
    args = parser.parse_args()

    articles, cafef_cnt, baodautu_cnt = crawl_and_combine_all(hours=args.hours)
    if articles:
        now_vn = datetime.now(VN_TZ)
        today_str = now_vn.strftime('%Y-%m-%d')
        ai_categories = [c for c in STANDARDIZED_CATEGORIES.keys() if c != "Khác"]
        ai_configured = (not args.no_ai) and bool(
            (os.environ.get("LOCAL_AI_BASE_URL") or os.environ.get("OPENAI_API_BASE") or "").strip()
            or (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
        )
        ai_analysis = None
        if not args.no_ai:
            articles, ai_analysis = analyze_articles_with_gemini(
                articles,
                categories=ai_categories,
                thinking_level=args.thinking_level,
                history_dir=args.output_dir,
                current_date_str=today_str,
            )
            if ai_analysis:
                cafef_cnt = sum(1 for a in articles if a.get('source') == 'CafeF')
                baodautu_cnt = sum(1 for a in articles if a.get('source') == 'Báo Đầu Tư')

        # Tính độ phủ thời gian thực tế của dữ liệu thu thập
        valid_dates = [
            a['pub_date'] for a in articles
            if isinstance(a.get('pub_date'), datetime)
        ]
        oldest_dt = min(valid_dates) if valid_dates else None
        coverage_hours = max(0.0, (now_vn - oldest_dt).total_seconds() / 3600.0) if oldest_dt else 0.0
        is_incomplete_24h = (args.hours >= 24) and (oldest_dt is None or coverage_hours < 18.0)
        crawl_meta = {
            "hours_requested": args.hours,
            "oldest_pub_date": oldest_dt.strftime('%H:%M %d/%m/%Y') if oldest_dt else "",
            "coverage_hours": round(coverage_hours, 1),
            "is_incomplete_24h": is_incomplete_24h,
            "ai_configured": ai_configured,
            "ai_failed": ai_configured and (ai_analysis is None),
        }

        md_file, json_file, dashboard_file, docx_file = export_reports(
            articles,
            cafef_cnt,
            baodautu_cnt,
            args.output_dir,
            export_docx=args.export_docx,
            ai_analysis=ai_analysis,
            crawl_meta=crawl_meta,
        )
        latest_dashboard_file = os.path.join(args.output_dir, "latest_dashboard.html")
        today_str = datetime.now(VN_TZ).strftime('%Y-%m-%d')
        archive_dir = os.path.join(args.output_dir, "archive")
        archive_day_file = os.path.join(archive_dir, f"{today_str}.html")

        print(f"\n[✓] Thành công! Đã tạo Báo cáo Hợp nhất:")
        print(f"    - Dashboard cố định: {os.path.abspath(latest_dashboard_file)}")
        print(f"    - Bản lưu theo ngày: {os.path.abspath(archive_day_file)}")
        print(f"    - Dashboard lịch sử: {os.path.abspath(dashboard_file) if dashboard_file else 'N/A'}")
        print(f"    - Markdown:          {os.path.abspath(md_file)}")
        print(f"    - JSON:              {os.path.abspath(json_file)}")
        if docx_file:
            print(f"    - Word (.docx):      {os.path.abspath(docx_file)}")

        if args.publish_github or os.environ.get("PUBLISH_GITHUB", "").strip().lower() == "true":
            publish_dashboard_to_github(
                latest_dashboard_file,
                archive_dir=archive_dir,
                report_date=today_str,
            )

        if args.open_browser:
            open_dashboard_in_browser(latest_dashboard_file)

        if args.send_email:
            ok = send_combined_email(
                articles,
                cafef_cnt,
                baodautu_cnt,
                dashboard_path=dashboard_file,
                docx_path=docx_file,
                ai_analysis=ai_analysis,
            )
            if not ok:
                sys.exit(1)
    else:
        print("\n[!] Không tìm thấy bài viết nào.")

if __name__ == '__main__':
    main()
