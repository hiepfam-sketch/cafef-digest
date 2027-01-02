#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bộ unit test tự động cho Gói A:
- A1: Chọn sitemap CafeF phủ đủ 24h ở mọi mốc ngày (01, 05, 16, 31, 01/01, 01/03).
- A2: Phân loại nguyên cụm, danh sách loại trừ ('mũ bảo hiểm') và nhóm 'Khác'.
- A3 & Dashboard gọn 2 phần: bỏ biểu đồ 7 trụ cột, gộp nhận định, thu gọn Kho tin gốc,
  chip Chủ đề nóng theo mã bài, cảnh báo thiếu 24h / AI lỗi, cú pháp JS sạch.
"""

import os
import re
import sys
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cafef_crawler as cc
import combined_crawler as comb
import dashboard_builder as db

VN_TZ = timezone(timedelta(hours=7))


class TestPackASitemapSelection(unittest.TestCase):
    def setUp(self):
        self.mock_index = [
            "https://cafef.vn/google-news-sitemap.xml",
            "https://cafef.vn/latest-news-sitemap.xml",
            "https://cafef.vn/sitemaps-2026-12-01-05.xml",
            "https://cafef.vn/sitemaps-2026-12-06-10.xml",
            "https://cafef.vn/sitemaps-2026-12-11-15.xml",
            "https://cafef.vn/sitemaps-2026-12-16-20.xml",
            "https://cafef.vn/sitemaps-2026-12-21-25.xml",
            "https://cafef.vn/sitemaps-2026-12-26-31.xml",
            "https://cafef.vn/sitemaps-2027-01-01-05.xml",
            "https://cafef.vn/sitemaps-2027-02-26-31.xml",
            "https://cafef.vn/sitemaps-2027-03-01-05.xml",
        ]

    def test_day_01_january_crosses_year(self):
        now = datetime(2027, 1, 1, 7, 0, tzinfo=VN_TZ)
        got = cc.select_sitemaps_for_window(self.mock_index, now - timedelta(hours=24), now)
        self.assertIn("https://cafef.vn/sitemaps-2026-12-26-31.xml", got)
        self.assertIn("https://cafef.vn/sitemaps-2027-01-01-05.xml", got)
        self.assertNotIn("https://cafef.vn/sitemaps-2026-12-01-05.xml", got)

    def test_day_05(self):
        now = datetime(2026, 12, 5, 7, 0, tzinfo=VN_TZ)
        got = cc.select_sitemaps_for_window(self.mock_index, now - timedelta(hours=24), now)
        self.assertIn("https://cafef.vn/sitemaps-2026-12-01-05.xml", got)
        self.assertNotIn("https://cafef.vn/sitemaps-2026-12-26-31.xml", got)

    def test_day_16_crosses_bucket(self):
        now = datetime(2026, 12, 16, 7, 0, tzinfo=VN_TZ)
        got = cc.select_sitemaps_for_window(self.mock_index, now - timedelta(hours=24), now)
        self.assertIn("https://cafef.vn/sitemaps-2026-12-11-15.xml", got)
        self.assertIn("https://cafef.vn/sitemaps-2026-12-16-20.xml", got)

    def test_day_31_end_of_month(self):
        now = datetime(2026, 12, 31, 7, 0, tzinfo=VN_TZ)
        got = cc.select_sitemaps_for_window(self.mock_index, now - timedelta(hours=24), now)
        self.assertIn("https://cafef.vn/sitemaps-2026-12-26-31.xml", got)

    def test_day_01_march_clamps_feb_31(self):
        now = datetime(2027, 3, 1, 7, 0, tzinfo=VN_TZ)
        got = cc.select_sitemaps_for_window(self.mock_index, now - timedelta(hours=24), now)
        self.assertIn("https://cafef.vn/sitemaps-2027-02-26-31.xml", got)
        self.assertIn("https://cafef.vn/sitemaps-2027-03-01-05.xml", got)


class TestPackACategoryMapping(unittest.TestCase):
    def test_helmet_not_banking(self):
        cat = comb.map_to_standard_category("Thời sự", "Xử phạt người đi xe không đội mũ bảo hiểm dịp lễ")
        self.assertEqual(cat, "Khác")

    def test_unmatched_goes_to_other_not_macro(self):
        cat = comb.map_to_standard_category("Xã hội", "Dự báo thời tiết miền Bắc rét đậm cuối tuần")
        self.assertEqual(cat, "Khác")

    def test_ai_substring_not_triggered_by_unrelated_words(self):
        cat = comb.map_to_standard_category("", "Lịch nghỉ lễ kéo dài khiến hành khách chọn đi máy bay")
        self.assertEqual(cat, "Khác")

    def test_source_category_priority(self):
        self.assertEqual(
            comb.map_to_standard_category("Tài chính - Ngân hàng", "Tin tổng hợp buổi sáng"),
            "Thị trường Chứng khoán & Tài chính - Ngân hàng",
        )
        self.assertEqual(
            comb.map_to_standard_category("Tài chính quốc tế", "Diễn biến mới"),
            "Kinh tế & Tài chính Quốc tế",
        )
        self.assertEqual(
            comb.map_to_standard_category("Đầu tư", "Giải ngân vốn đầu tư công đạt 94% kế hoạch"),
            "Kinh tế Vĩ mô, Đầu tư & Chính sách",
        )


class TestPackACompactDashboard(unittest.TestCase):
    def setUp(self):
        self.articles = [
            {
                "source": "CafeF",
                "title": "NHNN điều chỉnh lãi suất điều hành hỗ trợ thanh khoản ngân hàng",
                "std_category": "Thị trường Chứng khoán & Tài chính - Ngân hàng",
                "summary": "Lãi suất liên ngân hàng hạ nhiệt, tín dụng tăng 15%.",
                "url": "https://cafef.vn/bank-1.chn",
                "pub_date": datetime(2027, 1, 2, 6, 30, tzinfo=VN_TZ),
            },
            {
                "source": "Báo Đầu Tư",
                "title": "Giải ngân đầu tư công cao tốc Bắc Nam về đích sớm",
                "std_category": "Kinh tế Vĩ mô, Đầu tư & Chính sách",
                "summary": "Tổng vốn giải ngân đạt 93,9% kế hoạch năm.",
                "url": "https://baodautu.vn/dtc-1.html",
                "pub_date": datetime(2027, 1, 2, 6, 40, tzinfo=VN_TZ),
            },
            {
                "source": "CafeF",
                "title": "Xử phạt người không đội mũ bảo hiểm dịp Tết",
                "std_category": "Khác",
                "summary": "CSGT tăng cường kiểm tra giao thông.",
                "url": "https://cafef.vn/other-1.chn",
                "pub_date": datetime(2027, 1, 2, 6, 45, tzinfo=VN_TZ),
            },
        ]
        self.ai_analysis = {
            "model": "gemma-4-E4B-it.litertlm",
            "thinking_level": "local-deep",
            "executive_summary": "Tín dụng tăng 15%, đầu tư công đạt 93,9%.",
            "market_sentiment": {"label": "Tích cực", "reason": "Dòng vốn lưu thông tốt."},
            "hot_topics": ["lãi suất", "chủ đề hoàn toàn không có bài khớp xyz999"],
            "focus_deep_dives": [
                {
                    "key": "banking",
                    "icon": "🏦",
                    "title": "Tài chính – Ngân hàng",
                    "primary_category": "Thị trường Chứng khoán & Tài chính - Ngân hàng",
                    "article_count": 1,
                    "overview": "Thanh khoản ổn định.",
                    "featured_articles": [
                        {"source": "CafeF", "title": "NHNN điều chỉnh lãi suất", "url": "https://cafef.vn/bank-1.chn", "score": 9}
                    ],
                }
            ],
            "sector_insights": {
                "Thị trường Chứng khoán & Tài chính - Ngân hàng": "Đã có ở focus.",
                "Bất động sản & Hạ tầng đô thị": "Nguồn cung nhà ở xã hội cải thiện.",
            },
        }

    def test_compact_two_part_layout_with_ai(self):
        html_out = db.generate_html_dashboard(
            self.articles, 2, 1,
            generated_time=datetime(2027, 1, 2, 7, 0, tzinfo=VN_TZ),
            ai_analysis=self.ai_analysis,
            crawl_meta={"is_incomplete_24h": False, "ai_failed": False},
        )
        # Bỏ biểu đồ 7 trụ cột & 7 khu vực chuyên mục
        self.assertNotIn('<section class="analytics-card">', html_out)
        self.assertNotIn('class="category-section"', html_out)
        # Gộp nhận định các lĩnh vực khác + disclaimer AI
        self.assertIn("Điểm tin các lĩnh vực đáng chú ý khác", html_out)
        self.assertIn("Nguồn cung nhà ở xã hội cải thiện.", html_out)
        self.assertIn("có thể có sai sót", html_out)
        # Chip Chủ đề nóng: giữ chip có bài khớp, ẩn chip 0 bài khớp
        self.assertIn('data-topic="lãi suất" data-ids="0"', html_out)
        self.assertNotIn("xyz999", html_out)
        # Kho tin gốc thu gọn mặc định khi có AI
        self.assertIn('id="rawNewsDrawer" style="display: none;"', html_out)
        # Kiểm tra cú pháp JS sinh ra bằng node --check
        scripts = re.findall(r'<script>(.*?)</script>', html_out, re.S)
        self.assertEqual(len(scripts), 1)
        with tempfile.TemporaryDirectory() as tmp:
            js_path = os.path.join(tmp, "dash.js")
            with open(js_path, "w", encoding="utf-8") as jf:
                jf.write(scripts[0])
            subprocess.run(["node", "--check", js_path], check=True)

    def test_ai_failed_and_incomplete_24h_banners(self):
        html_out = db.generate_html_dashboard(
            self.articles, 2, 1,
            generated_time=datetime(2027, 1, 2, 7, 0, tzinfo=VN_TZ),
            ai_analysis=None,
            crawl_meta={
                "is_incomplete_24h": True,
                "oldest_pub_date": "06:30 02/01/2027",
                "coverage_hours": 0.5,
                "ai_failed": True,
            },
        )
        self.assertIn("Dữ liệu chưa đủ 24 giờ", html_out)
        self.assertIn("Hôm nay AI không chạy được", html_out)
        # Tự động mở sẵn Kho tin gốc khi AI lỗi
        self.assertIn('id="rawNewsDrawer" style="display: block;"', html_out)
        # Không gắn nhãn giả "Tiêu biểu" khi chưa có điểm AI
        self.assertNotIn("⭐ Tiêu biểu", html_out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
