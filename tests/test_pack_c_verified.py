#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bộ kiểm thử tự động cho Đợt 2 (Gói B gọn + Gói C 4 bước kiểm chứng + 4 bản sửa lỗi UI live):
- Kiểm chứng trích dẫn & số liệu (bắt số liệu bịa, tự sửa nhầm da_dat -> ke_hoach khi có 'dự kiến'/'mục tiêu').
- Tính nhãn tâm lý thị trường bằng code Python (Tích cực / Thận trọng / Trung tính).
- Xóa mã bài lộ [31] & kiểm tra con số hậu kiểm.
- Checkpoint từng bài và chỉ bật đối chiếu lịch sử khi có >= 3 ngày dữ liệu.
- 4 bản sửa lỗi live: mobile-collapsed sẵn trong HTML, aria-expanded, bigram topic matching không dính 'phở tái'.
"""

import os
import re
import sys
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import verified_ai_pipeline as vp
import gemini_analyzer as ga
import dashboard_builder as db

VN_TZ = timezone(timedelta(hours=7))


class TestPackCVerificationAndSentiment(unittest.TestCase):
    def test_verify_fact_drops_fabricated_and_fixes_plan_status(self):
        article = {
            "source": "Báo Đầu Tư",
            "title": "Bộ Tài chính đặt mục tiêu giải ngân đầu tư công đạt 95% trong năm 2027",
            "summary": "Theo kế hoạch dự kiến, tổng vốn đầu tư công sẽ đạt 790 nghìn tỷ đồng; năm 2026 đã giải ngân 93,9%.",
            "std_category": "Kinh tế Vĩ mô, Đầu tư & Chính sách",
            "url": "https://baodautu.vn/dtc.html",
        }
        raw_fact = {
            "linh_vuc": "dau_tu_cong",
            "su_kien": "Đặt mục tiêu giải ngân 95% năm 2027 sau khi đạt 93,9% năm 2026.",
            "so_lieu": [
                {
                    "gia_tri": "95%",
                    "do_luong": "tỷ lệ giải ngân năm 2027",
                    "trang_thai": "da_dat",  # Cố tình sai -> code phải sửa thành ke_hoach!
                    "trich_dan": "đặt mục tiêu giải ngân đầu tư công đạt 95% trong năm 2027",
                },
                {
                    "gia_tri": "93,9%",
                    "do_luong": "tỷ lệ giải ngân năm 2026",
                    "trang_thai": "da_dat",
                    "trich_dan": "năm 2026 đã giải ngân 93,9%",
                },
                {
                    "gia_tri": "999 tỷ USD",  # Số liệu bịa hoàn toàn -> phải bị loại!
                    "do_luong": "vốn FDI ảo",
                    "trang_thai": "da_dat",
                    "trich_dan": "vốn FDI ảo đạt 999 tỷ USD",
                },
            ],
            "tac_dong": "tich_cuc",
            "muc_quan_trong": 9,
        }
        verified = vp.verify_extracted_fact(raw_fact, article, 0)
        self.assertIsNotNone(verified)
        self.assertEqual(verified["dropped_metrics"], 1)
        self.assertEqual(len(verified["so_lieu"]), 2)
        self.assertEqual(verified["so_lieu"][0]["trang_thai"], "ke_hoach")
        self.assertEqual(verified["so_lieu"][1]["trang_thai"], "da_dat")

    def test_rule_based_market_sentiment(self):
        # Case 1: Tích cực (>=60% trọng số tích cực và 0 tin tiêu cực >=8/10)
        pos_facts = [
            {"muc_quan_trong": 9, "tac_dong": "tich_cuc"},
            {"muc_quan_trong": 8, "tac_dong": "tich_cuc"},
            {"muc_quan_trong": 6, "tac_dong": "tieu_cuc"},
            {"muc_quan_trong": 3, "tac_dong": "tieu_cuc"},  # <=4 bị bỏ qua
        ]
        s1 = vp.compute_market_sentiment_from_facts(pos_facts)
        self.assertEqual(s1["label"], "Tích cực")
        self.assertEqual(s1["positive_count"], 2)
        self.assertEqual(s1["negative_count"], 1)

        # Case 2: Có 1 tin tiêu cực 9/10 dù tích cực > 60% -> không thể là 'Tích cực', phải là 'Trung tính'
        mixed_facts = [
            {"muc_quan_trong": 9, "tac_dong": "tich_cuc"},
            {"muc_quan_trong": 9, "tac_dong": "tich_cuc"},
            {"muc_quan_trong": 9, "tac_dong": "tich_cuc"},
            {"muc_quan_trong": 9, "tac_dong": "tieu_cuc"},
        ]
        s2 = vp.compute_market_sentiment_from_facts(mixed_facts)
        self.assertEqual(s2["label"], "Trung tính")

        # Case 3: >= 2 tin tiêu cực >= 8/10 -> bắt buộc 'Thận trọng'
        cautious_facts = [
            {"muc_quan_trong": 9, "tac_dong": "tich_cuc"},
            {"muc_quan_trong": 9, "tac_dong": "tich_cuc"},
            {"muc_quan_trong": 9, "tac_dong": "tich_cuc"},
            {"muc_quan_trong": 8, "tac_dong": "tieu_cuc"},
            {"muc_quan_trong": 8, "tac_dong": "tieu_cuc"},
        ]
        s3 = vp.compute_market_sentiment_from_facts(cautious_facts)
        self.assertEqual(s3["label"], "Thận trọng")

    def test_clean_bracket_citations_and_audit_numbers(self):
        cleaned = vp.clean_bracket_citations("Tín dụng tăng 15% [12] và giải ngân đạt 93,9% [31, 47].")
        self.assertEqual(cleaned, "Tín dụng tăng 15% và giải ngân đạt 93,9%.")

        facts = [{"title": "Tín dụng tăng 15%", "su_kien": "Giải ngân đạt 93,9%", "so_lieu": []}]
        flagged = vp.audit_unverified_numbers("Tín dụng tăng 15%, còn xuất khẩu tăng 42,5%.", facts)
        self.assertEqual(flagged, ["42,5%"])

    def test_full_4_step_pipeline_and_3_day_history_gate(self):
        articles = [
            {
                "source": "CafeF",
                "title": "NHNN giữ lãi suất điều hành ổn định, tín dụng tăng 15%",
                "std_category": "Thị trường Chứng khoán & Tài chính - Ngân hàng",
                "summary": "Tín dụng toàn hệ thống đã tăng 15% so với đầu năm, thanh khoản ổn định.",
                "url": "https://cafef.vn/bank-a.chn",
                "pub_date": datetime(2027, 1, 2, 6, 0, tzinfo=VN_TZ),
            },
            {
                "source": "Báo Đầu Tư",
                "title": "Giải ngân đầu tư công dự kiến đạt 95% kế hoạch năm",
                "std_category": "Kinh tế Vĩ mô, Đầu tư & Chính sách",
                "summary": "Nhiều dự án cao tốc trọng điểm đẩy nhanh tiến độ giải ngân dự kiến 95%.",
                "url": "https://baodautu.vn/dtc-a.html",
                "pub_date": datetime(2027, 1, 2, 6, 15, tzinfo=VN_TZ),
            },
            {
                "source": "CafeF",
                "title": "Áp lực nợ xấu bất động sản gia tăng tại một số ngân hàng nhỏ",
                "std_category": "Thị trường Chứng khoán & Tài chính - Ngân hàng",
                "summary": "Tỷ lệ nợ xấu nội bảng tăng lên 4,2% gây áp lực trích lập dự phòng.",
                "url": "https://cafef.vn/bank-risk.chn",
                "pub_date": datetime(2027, 1, 2, 6, 20, tzinfo=VN_TZ),
            },
        ]

        with tempfile.TemporaryDirectory() as tmp:
            # Chỉ có 2 ngày lịch sử (<3) -> KHÔNG được bật so sánh lịch sử
            arch_dir = os.path.join(tmp, "archive")
            os.makedirs(arch_dir, exist_ok=True)
            with open(os.path.join(arch_dir, "manifest.json"), "w", encoding="utf-8") as mf:
                json.dump({
                    "days": [
                        {"date": "2027-01-01", "display_date": "01/01/2027", "brief": "Ngày 1", "key_facts": ["Tín dụng: 14%"]},
                        {"date": "2026-12-31", "display_date": "31/12/2026", "brief": "Ngày 2", "key_facts": ["Tín dụng: 13%"]},
                    ]
                }, mf)
            htxt, hcnt = vp._load_structured_history_context(tmp, "2027-01-02", min_days=3)
            self.assertEqual(htxt, "")
            self.assertEqual(hcnt, 2)

            # Thêm ngày thứ 3 -> Đủ >= 3 ngày -> kích hoạt đối chiếu key_facts
            with open(os.path.join(arch_dir, "manifest.json"), "w", encoding="utf-8") as mf:
                json.dump({
                    "days": [
                        {"date": "2027-01-01", "display_date": "01/01/2027", "key_facts": ["Tín dụng: 14%"]},
                        {"date": "2026-12-31", "display_date": "31/12/2026", "key_facts": ["Tín dụng: 13%"]},
                        {"date": "2026-12-30", "display_date": "30/12/2026", "key_facts": ["Tín dụng: 12%"]},
                    ]
                }, mf)
            htxt3, hcnt3 = vp._load_structured_history_context(tmp, "2027-01-02", min_days=3)
            self.assertEqual(hcnt3, 3)
            self.assertIn("Tín dụng: 14%", htxt3)

            def fake_chat(**kwargs):
                prompt = kwargs["user_prompt"]
                if "Đọc MỘT bài báo" in prompt:
                    self.assertEqual(kwargs["temperature"], 0.0)
                    if "nợ xấu" in prompt:
                        return json.dumps({
                            "linh_vuc": "ngan_hang",
                            "su_kien": "Tỷ lệ nợ xấu nội bảng tăng lên 4,2% tại một số ngân hàng nhỏ.",
                            "so_lieu": [{"gia_tri": "4,2%", "do_luong": "tỷ lệ nợ xấu", "trang_thai": "da_dat", "trich_dan": "Tỷ lệ nợ xấu nội bảng tăng lên 4,2%"}],
                            "tac_dong": "tieu_cuc",
                            "muc_quan_trong": 8,
                        }, ensure_ascii=False)
                    if "giải ngân" in prompt:
                        return json.dumps({
                            "linh_vuc": "dau_tu_cong",
                            "su_kien": "Giải ngân đầu tư công dự kiến đạt 95% kế hoạch năm.",
                            "so_lieu": [{"gia_tri": "95%", "do_luong": "tỷ lệ giải ngân ĐTC", "trang_thai": "da_dat", "trich_dan": "giải ngân dự kiến 95%"}],
                            "tac_dong": "tich_cuc",
                            "muc_quan_trong": 9,
                        }, ensure_ascii=False)
                    return json.dumps({
                        "linh_vuc": "ngan_hang",
                        "su_kien": "Tín dụng toàn hệ thống tăng 15% trong khi lãi suất ổn định.",
                        "so_lieu": [{"gia_tri": "15%", "do_luong": "tăng trưởng tín dụng", "trang_thai": "da_dat", "trich_dan": "Tín dụng toàn hệ thống đã tăng 15%"}],
                        "tac_dong": "tich_cuc",
                        "muc_quan_trong": 9,
                    }, ensure_ascii=False)
                if "Viết phân tích cho mảng" in prompt:
                    return json.dumps({
                        "du_kien": "Tín dụng đã tăng 15% [0], trong khi nợ xấu tăng lên 4,2% [2].",
                        "ham_y": "Áp lực trích lập dự phòng có thể ảnh hưởng biên lợi nhuận nhóm ngân hàng nhỏ.",
                        "can_theo_doi": "Theo dõi tỷ lệ nợ xấu quý I.",
                    }, ensure_ascii=False)
                return json.dumps({
                    "executive_summary": "Tín dụng tăng 15% [0] và giải ngân dự kiến 95% [1].",
                    "trend_vs_history": ["Tín dụng tiếp tục nhích từ 14% lên 15%."],
                    "opportunities": ["Đầu tư công tăng tốc"],
                    "risks": [],  # Cố tình để trống để kiểm tra quy tắc tự chèn rủi ro tiêu cực >=7/10
                    "hot_topics": ["tín dụng ngân hàng", "đầu tư công"],
                }, ensure_ascii=False)

            res = vp.run_verified_local_ai_pipeline(
                deduped_articles=articles,
                category_list=list(db.STANDARDIZED_CATEGORIES.keys()),
                original_count=3,
                local_dups_removed=0,
                base_url="http://mock:8088/v1",
                api_key="fold5-local",
                model_name="gemma-4-E4B-it.litertlm",
                timeout_sec=120,
                enable_thinking=False,
                focus_tracks=ga.FOCUS_TRACKS,
                call_chat_fn=fake_chat,
                parse_json_fn=ga._parse_json_lenient,
                map_article_brief_fn=ga._map_article_brief,
                history_dir=tmp,
                current_date_str="2027-01-02",
                max_fact_articles=10,
            )
            self.assertIsNotNone(res)
            # Xóa sạch mã bài [0], [1], [2]
            self.assertNotIn("[0]", res["executive_summary"])
            self.assertNotIn("[2]", res["focus_deep_dives"][0]["overview"])
            # Có 1 tin tiêu cực 8/10 -> tâm lý không được là 'Tích cực'
            self.assertEqual(res["market_sentiment"]["label"], "Trung tính")
            # Risks rỗng nhưng có tin tiêu cực 8/10 -> code tự chèn rủi ro thật
            self.assertTrue(len(res["risks"]) >= 1)
            self.assertIn("4,2%", res["risks"][0])
            # Đủ 3 ngày -> có trend_vs_history
            self.assertTrue(len(res.get("trend_vs_history") or []) >= 1)
            # Checkpoint tạm phải được dọn sạch sau khi hoàn tất
            self.assertFalse(os.path.isfile(os.path.join(arch_dir, ".facts_checkpoint_2027-01-02.json")))

    def test_real_call_local_ai_chat_signature_integration(self):
        """Đảm bảo verified_ai_pipeline truyền đúng tên tham số vào hàm thật ga._call_local_ai_chat."""
        from unittest.mock import patch

        sent_payloads = []

        class _FakeResp:
            def __init__(self, body_dict):
                self._raw = json.dumps(body_dict, ensure_ascii=False).encode("utf-8")

            def read(self):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout=60):
            payload = json.loads(req.data.decode("utf-8"))
            sent_payloads.append(payload)
            prompt = payload["messages"][1]["content"]
            if "Đọc MỘT bài báo" in prompt:
                content = json.dumps({
                    "linh_vuc": "ngan_hang",
                    "su_kien": "Tín dụng tăng 15%.",
                    "so_lieu": [{"gia_tri": "15%", "do_luong": "tín dụng", "trang_thai": "da_dat", "trich_dan": "tín dụng tăng 15%"}],
                    "tac_dong": "tich_cuc",
                    "muc_quan_trong": 8,
                }, ensure_ascii=False)
            elif "Viết phân tích cho mảng" in prompt:
                content = json.dumps({"du_kien": "Tín dụng tăng 15%.", "ham_y": "Có thể hỗ trợ tăng trưởng.", "can_theo_doi": "Lãi suất."}, ensure_ascii=False)
            else:
                content = json.dumps({"executive_summary": "Tín dụng tăng 15%.", "opportunities": ["Tín dụng tốt"], "risks": [], "hot_topics": ["tín dụng"]}, ensure_ascii=False)
            return _FakeResp({"choices": [{"message": {"content": content}}]})

        articles = [{
            "source": "CafeF",
            "title": "Tín dụng ngân hàng tăng 15%",
            "summary": "Toàn hệ thống ghi nhận tín dụng tăng 15%.",
            "std_category": "Thị trường Chứng khoán & Tài chính - Ngân hàng",
            "url": "https://cafef.vn/sig-test.chn",
            "pub_date": datetime(2027, 1, 2, 6, 0, tzinfo=VN_TZ),
        }]

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = vp.run_verified_local_ai_pipeline(
                deduped_articles=articles,
                category_list=list(db.STANDARDIZED_CATEGORIES.keys()),
                original_count=1,
                local_dups_removed=0,
                base_url="http://mock:8088/v1",
                api_key="fold5-local",
                model_name="gemma-4-E4B-it.litertlm",
                timeout_sec=60,
                enable_thinking=False,
                focus_tracks=ga.FOCUS_TRACKS,
                call_chat_fn=ga._call_local_ai_chat,
                parse_json_fn=ga._parse_json_lenient,
                map_article_brief_fn=ga._map_article_brief,
                history_dir=None,
                current_date_str="2027-01-02",
                max_fact_articles=5,
            )
        self.assertIsNotNone(res)
        self.assertEqual(sent_payloads[0]["model"], "gemma-4-E4B-it.litertlm")
        self.assertEqual(sent_payloads[0]["temperature"], 0.0)
        self.assertEqual(sent_payloads[-1]["temperature"], 0.25)


class TestLiveAuditUiFixes(unittest.TestCase):
    def test_bigram_topic_matching_never_matches_pho_tai(self):
        articles = [
            {
                "source": "CafeF",
                "title": "Tìm thấy hàng phở tái lăn giá chỉ 60.000 đồng tại Hà Nội",
                "summary": "Quán ăn đông khách dịp cuối tuần.",
                "std_category": "Khác",
                "url": "https://cafef.vn/pho-tai.chn",
            },
            {
                "source": "CafeF",
                "title": "Tái cấu trúc hệ thống ngân hàng và phân hóa lợi nhuận năm 2027",
                "summary": "Nhóm ngân hàng thương mại đẩy mạnh xử lý nợ xấu.",
                "std_category": "Thị trường Chứng khoán & Tài chính - Ngân hàng",
                "url": "https://cafef.vn/bank-restructure.chn",
            },
        ]
        ids = db._match_topic_article_ids("Tái cấu trúc ngành Ngân hàng và phân hóa lợi nhuận.", articles)
        self.assertEqual(ids, [1])

    def test_mobile_collapsed_default_and_aria_expanded_and_verified_labels(self):
        articles = [
            {
                "source": "CafeF",
                "title": "Tín dụng tăng 15%",
                "summary": "Thanh khoản ổn định.",
                "std_category": "Thị trường Chứng khoán & Tài chính - Ngân hàng",
                "url": "https://cafef.vn/a.chn",
                "pub_date": datetime(2027, 1, 2, 6, 0, tzinfo=VN_TZ),
            }
        ]
        ai = {
            "model": "gemma-4-E4B-it.litertlm",
            "thinking_level": "local-verified",
            "executive_summary": "Tín dụng tăng 15%.",
            "market_sentiment": {"label": "Trung tính", "reason": "Cân bằng.", "positive_count": 5, "negative_count": 2},
            "focus_deep_dives": [
                {
                    "key": "banking",
                    "icon": "🏦",
                    "title": "Tài chính – Ngân hàng",
                    "primary_category": "Thị trường Chứng khoán & Tài chính - Ngân hàng",
                    "article_count": 1,
                    "overview": "Tín dụng đã tăng 15%.",
                    "trend_impact": "Thanh khoản có thể tiếp tục ổn định.",
                    "watchlist": "Theo dõi lãi suất.",
                    "verified_mode": True,
                    "featured_articles": [{"source": "CafeF", "title": "Tín dụng tăng 15%", "url": "https://cafef.vn/a.chn", "score": 9}],
                }
            ],
        }
        html_out = db.generate_html_dashboard(
            articles, 1, 0,
            generated_time=datetime(2027, 1, 2, 7, 0, tzinfo=VN_TZ),
            ai_analysis=ai,
        )
        self.assertIn('class="ai-focus-grid mobile-collapsed" id="aiFocusGrid"', html_out)
        self.assertIn('id="aiCollapseBtn" aria-expanded="true"', html_out)
        self.assertIn('id="aiFocusMobileToggle" data-count="1" aria-expanded="false"', html_out)
        self.assertIn("📌 Dữ kiện:", html_out)
        self.assertIn("💡 Hàm ý:", html_out)
        self.assertIn("5 tích cực · 2 tiêu cực", html_out)
        self.assertEqual([t["key"] for t in ga.FOCUS_TRACKS], ["banking", "public_investment", "fdi", "real_estate"])

        scripts = re.findall(r'<script>(.*?)</script>', html_out, re.S)
        with tempfile.TemporaryDirectory() as tmp:
            js_path = os.path.join(tmp, "dash2.js")
            with open(js_path, "w", encoding="utf-8") as jf:
                jf.write(scripts[0])
            subprocess.run(["node", "--check", js_path], check=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
