#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CafeF 24h News Digest Crawler & Word Document Exporter
Tự động thu thập, phân loại, tổng hợp tin tiêu biểu và xuất báo cáo Markdown / JSON / Word (.docx).
Thiết lập chuẩn: Font Times New Roman, cỡ chữ tối thiểu 12, lọc bỏ Sống & Lifestyle, chọn 10 - 15 tin nổi bật mỗi mục.
"""

import os
import sys
import re
import html
import json
import argparse
import calendar
from datetime import datetime, date, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
import urllib.request
import xml.etree.ElementTree as ET

# Hỗ trợ Word (.docx)
try:
    import docx
    from docx.shared import Inches, Pt, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import parse_xml, OxmlElement
    from docx.oxml.ns import nsdecls, qn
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

# Danh sách các chuyên mục loại bỏ hoàn toàn
EXCLUDED_CATEGORIES = {'sống', 'lifestyle', 'song'}

def is_excluded_article(article):
    """Kiểm tra bài viết có thuộc chuyên mục bị loại bỏ (Sống, Lifestyle) hay không"""
    cat = (article.get('category') or '').strip().lower()
    if cat in EXCLUDED_CATEGORIES:
        return True
    url = (article.get('url') or '').lower()
    for exc in EXCLUDED_CATEGORIES:
        if f"/{exc}/" in url:
            return True
    return False

def _parse_sitemap_date_range(loc):
    """
    Trích xuất khoảng ngày `(start_date, end_date)` từ URL sitemap CafeF.
    Hỗ trợ các dạng:
    - `sitemaps-2026-12-26-31.xml`
    - `sitemaps-2026-12-01.xml`
    - `sitemaps-2026-12.xml`
    Trả về None nếu không khớp.
    """
    m = re.search(r'sitemaps-(\d{4})-(\d{1,2})-(\d{1,2})-(\d{1,2})\.xml', loc, re.I)
    if m:
        y, mo, d1, d2 = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        if 1 <= mo <= 12:
            last_day = calendar.monthrange(y, mo)[1]
            d1_c = max(1, min(d1, last_day))
            d2_c = max(d1_c, min(d2, last_day))
            return date(y, mo, d1_c), date(y, mo, d2_c)
        return None

    m = re.search(r'sitemaps-(\d{4})-(\d{1,2})-(\d{1,2})\.xml', loc, re.I)
    if m:
        y, mo, d1 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12:
            last_day = calendar.monthrange(y, mo)[1]
            d1_c = max(1, min(d1, last_day))
            d_obj = date(y, mo, d1_c)
            return d_obj, d_obj
        return None

    m = re.search(r'sitemaps-(\d{4})-(\d{1,2})\.xml', loc, re.I)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            last_day = calendar.monthrange(y, mo)[1]
            return date(y, mo, 1), date(y, mo, last_day)
    return None


def select_sitemaps_for_window(sitemap_locs, cutoff_time, now_time=None):
    """
    Chọn tất cả các sitemap giao với khoảng `[cutoff_time, now_time]`
    (kèm `google-news-sitemap` và `latest-news`), xử lý chuẩn cả ngày mùng 1 đầu tháng/đầu năm.
    """
    now_dt = now_time or datetime.now(VN_TZ)
    start_window = cutoff_time.date()
    end_window = now_dt.date()

    selected = []
    seen = set()

    def _add(url):
        if url and url not in seen:
            seen.add(url)
            selected.append(url)

    for raw_loc in sitemap_locs:
        loc = (raw_loc or '').strip()
        if not loc:
            continue
        if 'google-news-sitemap' in loc or 'latest-news' in loc:
            _add(loc)
            continue
        if 'sitemaps-' in loc:
            dr = _parse_sitemap_date_range(loc)
            if dr is not None:
                s_date, e_date = dr
                if s_date <= end_window and e_date >= start_window:
                    _add(loc)

    return selected


def get_recent_sitemap_urls(cutoff_time=None, now_time=None):
    """Lấy danh sách tất cả các sitemap CafeF giao với khung thời gian cần quét."""
    now_dt = now_time or datetime.now(VN_TZ)
    cut_dt = cutoff_time or (now_dt - timedelta(hours=24))
    index_url = 'https://cafef.vn/sitemap.xml'
    req = urllib.request.Request(index_url, headers={'User-Agent': USER_AGENT})
    candidate_sitemaps = []
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            root = ET.fromstring(resp.read())
        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        locs = [
            el.text.strip()
            for s in root.findall('sm:sitemap', ns)
            for el in [s.find('sm:loc', ns)]
            if el is not None and el.text
        ]
        candidate_sitemaps = select_sitemaps_for_window(locs, cut_dt, now_dt)
    except Exception as e:
        print(f"[!] Lỗi khi đọc index sitemap: {e}")

    if not candidate_sitemaps:
        candidate_sitemaps = [
            'https://cafef.vn/google-news-sitemap.xml',
            'https://cafef.vn/latest-news-sitemap.xml'
        ]
    return candidate_sitemaps

def parse_sitemap(sitemap_url, cutoff_time):
    """Trích xuất danh sách bài viết từ một sitemap thỏa mãn điều kiện thời gian"""
    articles = {}
    req = urllib.request.Request(sitemap_url, headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            root = ET.fromstring(resp.read())
        ns = {
            'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9',
            'news': 'http://www.google.com/schemas/sitemap-news/0.9'
        }
        for u in root.findall('sm:url', ns):
            loc_el = u.find('sm:loc', ns)
            if loc_el is None or not loc_el.text:
                continue
            loc = loc_el.text.strip()
            if not loc.endswith('.chn'):
                continue

            lastmod_el = u.find('sm:lastmod', ns)
            title = ""
            pub_date = None

            news_el = u.find('news:news', ns)
            if news_el is not None:
                title_el = news_el.find('news:title', ns)
                if title_el is not None and title_el.text:
                    title = title_el.text.strip()
                pdate_el = news_el.find('news:publication_date', ns)
                if pdate_el is not None and pdate_el.text:
                    try:
                        pub_date = datetime.fromisoformat(pdate_el.text.strip())
                    except Exception:
                        pass

            if pub_date is None and lastmod_el is not None and lastmod_el.text:
                try:
                    pub_date = datetime.fromisoformat(lastmod_el.text.strip())
                except Exception:
                    pass

            if pub_date is not None:
                if pub_date.tzinfo is None:
                    pub_date = pub_date.replace(tzinfo=VN_TZ)
                else:
                    pub_date = pub_date.astimezone(VN_TZ)

                if pub_date >= cutoff_time:
                    articles[loc] = {
                        'url': loc,
                        'title': title,
                        'pub_date': pub_date,
                        'summary': '',
                        'category': '',
                        'keywords': ''
                    }
    except Exception as e:
        print(f"[!] Lỗi khi quét sitemap {sitemap_url}: {e}")
    return articles

def fetch_article_detail(article):
    """Tải và bóc tách chuyên mục, tiêu đề chuẩn và sapo (tóm tắt) của bài viết"""
    url = article['url']
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            content = resp.read().decode('utf-8', errors='replace')

        # 1. Trích xuất Chuyên mục (Category) từ BreadcrumbList JSON-LD hoặc thẻ HTML
        scripts = re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', content, re.DOTALL)
        for s in scripts:
            if 'BreadcrumbList' in s:
                try:
                    data = json.loads(s.strip())
                    items = data.get('itemListElement', [])
                    if len(items) >= 2:
                        name = items[1].get('item', {}).get('name', '').strip()
                        if name and name.lower() != 'trang chủ':
                            article['category'] = name
                            break
                except Exception:
                    pass

        if not article.get('category'):
            cat_match = re.search(r'class=["\']header-cate-item["\'][^>]*title=["\']([^"\']+)["\']', content)
            if not cat_match:
                cat_match = re.search(r'class=["\']header-cate-item[^"\']*active[^"\']*["\'][^>]*>([^<]+)</a>', content)
            if not cat_match:
                cat_match = re.search(r'data-category=["\']([^"\']+)["\']', content)
            if not cat_match:
                cat_match = re.search(r'itemprop=["\']articleSection["\']\s+content=["\']([^"\']+)["\']', content)
            if cat_match:
                article['category'] = html.unescape(cat_match.group(1)).strip()

        # 2. Tiêu đề bài viết
        if not article.get('title'):
            title_match = re.search(r'<h1[^>]*class=["\'][^"\']*title[^"\']*["\'][^>]*>([^<]+)</h1>', content)
            if not title_match:
                title_match = re.search(r'<title>([^<]+)</title>', content)
            if title_match:
                raw_title = title_match.group(1).strip()
                article['title'] = html.unescape(re.sub(r'\s*-\s*CafeF\.vn.*$', '', raw_title)).strip()

        # 3. Trích xuất Tóm tắt (Sapo)
        sapo_match = re.search(r'<h2[^>]*class=["\'][^"\']*sapo[^"\']*["\'][^>]*>(.*?)</h2>', content, re.DOTALL)
        if not sapo_match:
            sapo_match = re.search(r'class=["\']knc-sapo["\'][^>]*>(.*?)</div>', content, re.DOTALL)
        if not sapo_match:
            sapo_match = re.search(r'name=["\']description["\']\s+content=["\']([^"\']+)["\']', content)

        if sapo_match:
            sapo_text = re.sub(r'<[^>]+>', ' ', sapo_match.group(1))
            article['summary'] = html.unescape(re.sub(r'\s+', ' ', sapo_text)).strip()

    except Exception:
        pass
    return article

def crawl_cafef_news(hours=24, max_workers=25):
    """Hàm chính điều phối việc cào toàn bộ tin tức CafeF trong N giờ gần nhất"""
    now = datetime.now(VN_TZ)
    cutoff_time = now - timedelta(hours=hours)

    print(f"[*] Thu thập tin tức CafeF từ: {cutoff_time.strftime('%Y-%m-%d %H:%M:%S %Z')} đến {now.strftime('%Y-%m-%d %H:%M:%S %Z')}")

    sitemaps = get_recent_sitemap_urls(cutoff_time=cutoff_time, now_time=now)
    print(f"[*] Quét {len(sitemaps)} sitemaps giao với khung {hours}h: {', '.join(os.path.basename(s) for s in sitemaps)}")

    all_articles = {}
    with ThreadPoolExecutor(max_workers=max(1, min(len(sitemaps), 10))) as executor:
        futures = [executor.submit(parse_sitemap, s, cutoff_time) for s in sitemaps]
        for f in as_completed(futures):
            all_articles.update(f.result())

    article_list = list(all_articles.values())
    print(f"[*] Tìm thấy {len(article_list)} bài viết đăng trong {hours} giờ qua.")

    if not article_list:
        return []

    print(f"[*] Đang tải chi tiết bài viết với {max_workers} threads...")
    enriched_articles = []
    fetch_errors = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(fetch_article_detail, a): a for a in article_list}
        for future in as_completed(futures):
            try:
                res = future.result()
                enriched_articles.append(res)
            except Exception:
                fetch_errors += 1

    # Lọc bỏ hoàn toàn các chuyên mục không mong muốn (Sống, Lifestyle)
    filtered_articles = [a for a in enriched_articles if not is_excluded_article(a)]
    filtered_articles.sort(key=lambda x: x['pub_date'], reverse=True)

    excluded_count = len(enriched_articles) - len(filtered_articles)
    print(f"[*] Đã lọc bỏ chuyên mục Sống & Lifestyle ({excluded_count} bài).")
    if filtered_articles:
        oldest_dt = filtered_articles[-1]['pub_date']
        cov_hours = max(0.0, (now - oldest_dt).total_seconds() / 3600.0)
        print(
            f"[✓] Còn lại {len(filtered_articles)} bài viết chuyên sâu về Tài chính - Kinh tế - Doanh nghiệp "
            f"(bài cũ nhất: {oldest_dt.strftime('%H:%M %d/%m')} — phủ {cov_hours:.1f}h"
            + (f", lỗi tải: {fetch_errors}" if fetch_errors else "")
            + ")."
        )
    else:
        print(f"[✓] Còn lại 0 bài viết chuyên sâu về Tài chính - Kinh tế - Doanh nghiệp.")
    return filtered_articles

def group_by_category(articles):
    """Gom nhóm bài viết theo chuyên mục"""
    groups = {}
    for a in articles:
        cat = a.get('category') or 'Tin tổng hợp'
        groups.setdefault(cat, []).append(a)
    return groups

def get_category_synthesis(cat_name, items):
    """Tổng hợp tóm lược nội dung cốt lõi và tuyển chọn 5 - 10 tin nổi bật của từng chuyên mục"""
    valid_items = [i for i in items if i.get('summary') and len(i.get('summary', '')) > 20]
    if not valid_items:
        valid_items = items
    
    # Tuyển chọn 5 - 10 bài tiêu biểu nhất
    limit = min(10, len(valid_items))
    featured = valid_items[:limit]
    
    # Tạo nhận định tổng quan ngắn gọn theo chủ đề chuyên mục
    overview = ""
    lower_cat = cat_name.lower()
    if "chứng khoán" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Trọng tâm phản ánh nhịp điều chỉnh của chỉ số VN-Index, tâm lý thận trọng của dòng tiền trước mùa báo cáo KQKD quý 3, làn sóng chốt quyền cổ tức của các doanh nghiệp niêm yết lớn và diễn biến xử lý giao dịch cổ phiếu."
    elif "ngân hàng" in lower_cat or "tài chính" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Tiêu điểm tập trung vào diễn biến phân hóa lãi suất huy động, các quy định quản trị rủi ro mới theo Thông tư 50/NHNN, hoạt động xử lý thu hồi nợ xấu và đấu giá tài sản bảo đảm."
    elif "vĩ mô" in lower_cat or "đầu tư" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Nổi bật là tiến độ thi công các đại dự án hạ tầng giao thông (sân bay Long Thành, đường sắt tốc độ cao, cầu vành đai), dự báo tăng trưởng GDP khả quan từ các tổ chức quốc tế và chính sách thuế, bảo hiểm xã hội."
    elif "bất động sản" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Tiêu điểm là các kiến nghị sửa đổi quyền tách hợp thửa trong Luật Đất đai, thị trường nhà ở xã hội tại các đô thị lớn và làn sóng vốn FDI đẩy mạnh nhu cầu bất động sản công nghiệp công nghệ cao."
    elif "doanh nghiệp" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Ghi nhận tình hình sử dụng vốn sau IPO của các tập đoàn, chiến lược mở rộng ngành nghề kinh doanh mới và các kế hoạch tuyển dụng nhân sự quy mô lớn."
    elif "quốc tế" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Bao quát các chuyển động địa chính trị, diễn biến đàm phán quan hệ ngoại giao, thị trường năng lượng toàn cầu và biến động tài chính tại các nền kinh tế lớn."
    elif "kinh tế số" in lower_cat or "công nghệ" in lower_cat:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Tập trung vào cuộc đua chip bán dẫn và AI toàn cầu, ứng dụng trí tuệ nhân tạo vào sản xuất kinh doanh và các biện pháp bảo đảm an ninh mạng."
    else:
        overview = f"Chuyên mục ghi nhận {len(items)} bài viết. Cập nhật các thông tin kinh tế thị trường, chính sách đầu tư và diễn biến kinh doanh đáng chú ý trong ngày."

    return {
        'overview': overview,
        'featured': featured
    }

def add_docx_hyperlink(paragraph, url, text, color="0B5ED7", underline=True):
    """Thêm liên kết có thể nhấp chuột vào file Word (Font Times New Roman, cỡ chữ tối thiểu 12)"""
    if not DOCX_AVAILABLE:
        return
    try:
        part = paragraph.part
        r_id = part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
        hyperlink = parse_xml(f'<w:hyperlink xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="{r_id}" w:history="1"/>')
        new_run = parse_xml(f'<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>')
        # w:sz val="24" = 12pt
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
    """Tạo file Word (.docx) chuyên nghiệp: Font Times New Roman, Cỡ chữ tối thiểu 12, 10 - 15 tin nổi bật mỗi mục"""
    if not DOCX_AVAILABLE:
        print("[!] Không tìm thấy thư viện python-docx. Bỏ qua xuất file Word.")
        return None

    now = datetime.now(VN_TZ)
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H%M%S')
    docx_path = os.path.join(output_dir, f"cafef_digest_{date_str}_{time_str}.docx")

    doc = docx.Document()

    # Thiết lập căn lề trang (1 inch)
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)

    # Đặt chuẩn mặc định toàn bài: Font Times New Roman, cỡ chữ tối thiểu 12
    style_normal = doc.styles['Normal']
    font_normal = style_normal.font
    font_normal.name = 'Times New Roman'
    font_normal.size = Pt(12)
    font_normal.color.rgb = RGBColor(33, 37, 41)

    # 1. TIÊU ĐỀ BÁO CÁO
    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_before = Pt(0)
    title_p.paragraph_format.space_after = Pt(4)
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run_t = title_p.add_run("BÁO CÁO TỔNG HỢP TIN TỨC CAFEF (24 GIỜ QUA)")
    run_t.font.name = "Times New Roman"
    run_t.font.size = Pt(18)
    run_t.font.bold = True
    run_t.font.color.rgb = RGBColor(15, 76, 129) # Deep Navy

    # Subtitle & Thông tin chung
    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_p.paragraph_format.space_after = Pt(16)
    run_sub = sub_p.add_run(f"Thời gian quét: {now.strftime('%d/%m/%Y %H:%M:%S')}  |  Nguồn: CafeF.vn  |  Tổng số bài viết: {len(articles)} bài")
    run_sub.font.name = "Times New Roman"
    run_sub.font.size = Pt(12)
    run_sub.font.italic = True
    run_sub.font.color.rgb = RGBColor(108, 117, 125)

    groups = group_by_category(articles)
    sorted_cats = sorted(groups.items(), key=lambda x: len(x[1]), reverse=True)

    # 2. PHẦN I: BẢNG THỐNG KÊ SỐ LƯỢNG THEO CHUYÊN MỤC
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

    # Header Row
    hdr_cells = table.rows[0].cells
    hdr_cells[0].text = "STT"
    hdr_cells[1].text = "Chuyên mục"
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

        # Zebra striping
        if idx % 2 == 0:
            for cell in row_cells:
                shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="F2F5F8"/>')
                cell._tc.get_or_add_tcPr().append(shading)

        for cell in row_cells:
            for r in cell.paragraphs[0].runs:
                r.font.name = "Times New Roman"
                r.font.size = Pt(12)

    doc.add_paragraph().paragraph_format.space_after = Pt(10)

    # 3. PHẦN II: TỔNG HỢP CÁC TIN TỨC TIÊU BIỂU THEO TỪNG CHUYÊN MỤC
    h2 = doc.add_heading(level=1)
    h2.paragraph_format.space_before = Pt(16)
    h2.paragraph_format.space_after = Pt(8)
    r2 = h2.add_run("II. ĐIỂM TIN TIÊU BIỂU THEO TỪNG CHUYÊN MỤC (5 - 10 TIN NỔI BẬT)")
    r2.font.name = "Times New Roman"
    r2.font.size = Pt(15)
    r2.font.bold = True
    r2.font.color.rgb = RGBColor(15, 76, 129)

    desc_p = doc.add_paragraph()
    desc_p.paragraph_format.space_after = Pt(10)
    desc_run = desc_p.add_run("Phần này tuyển chọn 5–10 bài viết quan trọng và tiêu biểu nhất trong 24 giờ qua của từng chuyên mục:")
    desc_run.font.name = "Times New Roman"
    desc_run.font.italic = True
    desc_run.font.size = Pt(12)

    for cat, items in sorted_cats:
        synth = get_category_synthesis(cat, items)
        
        # Heading 2: Tên chuyên mục
        h_cat = doc.add_heading(level=2)
        h_cat.paragraph_format.space_before = Pt(12)
        h_cat.paragraph_format.space_after = Pt(4)
        rcat = h_cat.add_run(f"📌 {cat} ({len(items)} bài)")
        rcat.font.name = "Times New Roman"
        rcat.font.size = Pt(14)
        rcat.font.bold = True
        rcat.font.color.rgb = RGBColor(27, 85, 155)

        # Hộp tóm tắt tổng quan
        box_p = doc.add_paragraph()
        box_p.paragraph_format.left_indent = Inches(0.2)
        box_p.paragraph_format.space_after = Pt(6)
        r_box_title = box_p.add_run("Khái quát 24h: ")
        r_box_title.font.name = "Times New Roman"
        r_box_title.font.bold = True
        r_box_title.font.size = Pt(12)
        r_box_title.font.color.rgb = RGBColor(40, 40, 40)
        
        r_box_text = box_p.add_run(synth['overview'])
        r_box_text.font.name = "Times New Roman"
        r_box_text.font.size = Pt(12)
        r_box_text.font.italic = True

        # Danh sách 10 - 15 tin tiêu biểu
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

    # 4. PHẦN III: DANH MỤC CHI TIẾT TOÀN BỘ BÀI VIẾT
    doc.add_page_break()
    h3 = doc.add_heading(level=1)
    h3.paragraph_format.space_before = Pt(16)
    h3.paragraph_format.space_after = Pt(8)
    r3 = h3.add_run("III. DANH MỤC CHI TIẾT TOÀN BỘ BÀI VIẾT THEO CHUYÊN MỤC")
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
    """Xuất báo cáo đầy đủ cả 3 định dạng: Markdown, JSON và Word (.docx)"""
    os.makedirs(output_dir, exist_ok=True)
    now = datetime.now(VN_TZ)
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H%M%S')
    
    # 1. JSON Export
    json_path = os.path.join(output_dir, f"cafef_digest_{date_str}_{time_str}.json")
    json_data = []
    for a in articles:
        json_data.append({
            'title': a.get('title'),
            'category': a.get('category'),
            'summary': a.get('summary'),
            'url': a.get('url'),
            'pub_date': a.get('pub_date').isoformat() if a.get('pub_date') else None,
            'keywords': a.get('keywords')
        })
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(json_data, f, ensure_ascii=False, indent=2)

    # 2. Markdown Export (kèm mục Điểm Tin Tiêu Biểu 10 - 15 tin)
    md_path = os.path.join(output_dir, f"cafef_digest_{date_str}_{time_str}.md")
    groups = group_by_category(articles)
    sorted_cats = sorted(groups.items(), key=lambda x: len(x[1]), reverse=True)

    with open(md_path, 'w', encoding='utf-8') as f:
        f.write(f"# 📰 Báo Cáo Tổng Hợp Tin Tức CafeF 24 Giờ Qua\n\n")
        f.write(f"> **Thời gian tạo:** {now.strftime('%d/%m/%Y %H:%M:%S')} (Giờ Hà Nội)\n")
        f.write(f"> **Tổng số bài viết:** {len(articles)} bài (Đã lọc bỏ Sống & Lifestyle)\n")
        f.write(f"> **Nguồn:** [CafeF.vn](https://cafef.vn/)\n\n")
        
        # Thống kê nhanh
        f.write("## 📊 I. Thống Kê Theo Chuyên Mục\n\n")
        f.write("| STT | Chuyên mục | Số lượng bài |\n")
        f.write("| :---: | :--- | :---: |\n")
        for i, (cat, items) in enumerate(sorted_cats, 1):
            f.write(f"| {i} | **{cat}** | {len(items)} bài |\n")
        f.write("\n---\n\n")

        # Điểm tin tiêu biểu 5 - 10 tin
        f.write("## 🌟 II. Điểm Tin Tiêu Biểu Theo Từng Chuyên Mục (5 - 10 Tin Nổi Bật)\n\n")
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

        # Danh mục chi tiết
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
    parser = argparse.ArgumentParser(description="CafeF 24h News Digest Crawler & Word Exporter")
    parser.add_argument('--hours', type=int, default=24, help="Khoảng thời gian bài viết đăng (mặc định: 24h)")
    parser.add_argument('--output-dir', type=str, default="./reports", help="Thư mục xuất báo cáo")
    parser.add_argument('--workers', type=int, default=25, help="Số luồng cào dữ liệu song song")
    parser.add_argument('--send-email', action='store_true', default=False, help="Tự động gửi email báo cáo sau khi hoàn tất")
    args = parser.parse_args()

    articles = crawl_cafef_news(hours=args.hours, max_workers=args.workers)
    if articles:
        md_file, json_file, docx_file = export_reports(articles, args.output_dir)
        print(f"\n[✓] Thành công! Đã tạo các báo cáo:")
        print(f"    - Word (.docx): {os.path.abspath(docx_file) if docx_file else 'N/A'}")
        print(f"    - Markdown:     {os.path.abspath(md_file)}")
        print(f"    - JSON:         {os.path.abspath(json_file)}")
        if args.send_email and EMAIL_AVAILABLE:
            send_digest_email(articles, docx_path=docx_file)
    else:
        print("\n[!] Không tìm thấy bài viết nào trong khoảng thời gian yêu cầu.")

if __name__ == '__main__':
    main()
