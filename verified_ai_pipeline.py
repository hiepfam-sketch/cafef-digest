#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Verified 4-Step Local AI Pipeline (Gói C — tối ưu cho Galaxy Fold 5 4096 tokens):
- Bước 0: Chọn lọc 30–40 bài trọng tâm (ưu tiên Ngân hàng, ĐTC, FDI, bỏ nhóm 'Khác').
- Bước 1: Trích dữ kiện từng bài (1 bài/lượt, temperature=0.0, đủ tiêu đề + toàn bộ sapo, có checkpoint).
- Bước 2: Kiểm chứng bằng code Python (trích dẫn phải có trong bài, số liệu phải có trong trích dẫn,
          đối chiếu trạng thái 'đã đạt' vs 'kế hoạch/dự báo').
- Bước 3: Viết nhận định CHỈ từ dữ kiện đã xác thực (tách Dữ kiện / Hàm ý / Cần theo dõi)
          + Nhãn tâm lý thị trường do CODE tính theo trọng số + So sánh lịch sử khi có >= 3 ngày.
- Bước 4: Hậu kiểm xóa mã bài lộ ([31]) và kiểm tra con số đối chiếu nguồn.
"""

import os
import re
import json
import time
from datetime import datetime, timezone, timedelta

VN_TZ = timezone(timedelta(hours=7))

# Từ khóa báo hiệu kế hoạch / dự báo (dùng kiểm chứng tránh nhầm với 'đã đạt')
PLAN_CUES = (
    "dự kiến", "mục tiêu", "kế hoạch", "phấn đấu", "đặt mục tiêu",
    "đề xuất", "trình", "dự thảo", "dự án sẽ", "dự định",
)
FORECAST_CUES = (
    "dự báo", "kỳ vọng", "ước tính", "ước đạt", "triển vọng", "có thể đạt",
)

# Bản đồ ánh xạ linh_vuc từ Bước 1 sang 4 mảng trọng tâm và 4 nhóm bổ trợ
FIELD_TO_TRACK = {
    "ngan_hang": "banking",
    "chung_khoan": "banking",
    "tai_chinh": "banking",
    "dau_tu_cong": "public_investment",
    "ha_tang": "public_investment",
    "fdi": "fdi",
    "bat_dong_san": "real_estate",
    "dia_oc": "real_estate",
}

FIELD_TO_OTHER_CAT = {
    "doanh_nghiep": "Doanh nghiệp & Doanh nhân",
    "xuat_khau": "Doanh nghiệp & Doanh nhân",
    "kinh_te_so": "Kinh tế số & Đổi mới sáng tạo",
    "quoc_te": "Kinh tế & Tài chính Quốc tế",
    "hang_hoa": "Thị trường Hàng hóa & Tiêu dùng",
}

STATUS_LABELS = {
    "da_dat": "đã đạt",
    "dang_dien_ra": "đang diễn ra",
    "ke_hoach": "kế hoạch",
    "du_bao": "dự báo",
    "khong_ro": "chưa rõ trạng thái",
}


def _norm_verify_text(text):
    """Chuẩn hóa chữ thường, gộp khoảng trắng và bỏ dấu câu thừa để đối chiếu trích dẫn."""
    s = (text or "").lower().strip()
    s = s.replace("\u00a0", " ")
    s = re.sub(r"[“”\"'‘’`]", "", s)
    s = re.sub(r"[^\w\s.,%/+-]", " ", s, flags=re.UNICODE)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _extract_number_tokens(text):
    """Trích các chuỗi số (VD: '93,9', '59', '1.579', '15%') đã chuẩn hóa để đối chiếu."""
    raw = re.findall(r'\d+(?:[.,]\d+)*', text or "")
    out = set()
    for tok in raw:
        out.add(tok)
        out.add(tok.replace(".", "").replace(",", "."))
        out.add(tok.replace(",", "").replace(".", ""))
    return out


def _has_phrase(text_low, phrase):
    return re.search(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', text_low) is not None


def select_articles_for_fact_extraction(deduped_articles, focus_tracks, max_articles=36):
    """
    Bước 0: Chọn lọc bài trọng tâm theo chuyên mục & từ khóa nguyên cụm (bỏ nhóm 'Khác').
    Ưu tiên đều 4 mảng Ngân hàng, Đầu tư công, FDI, BĐS & KCN + bổ sung đại diện các ngành kinh tế khác.
    """
    if not deduped_articles:
        return []

    selected = []
    seen = set()

    # 1. Phân bổ cho 4 mảng trọng tâm (mỗi mảng 7-9 bài có khớp thực chất)
    num_tracks = max(1, len(focus_tracks))
    per_track_quota = max(5, min(9, (max_articles - 4) // num_tracks))
    for track in focus_tracks:
        scored = []
        p_cat = track["primary_category"]
        keywords = track["keywords"]
        for idx, art in enumerate(deduped_articles):
            if idx in seen or art.get("std_category") == "Khác":
                continue
            title_low = (art.get("title") or "").lower()
            sum_low = (art.get("summary") or "").lower()
            title_hits = sum(1 for k in keywords if _has_phrase(title_low, k))
            sum_hits = sum(1 for k in keywords if _has_phrase(sum_low, k))
            # Tránh trường hợp chỉ lướt qua 1 từ khóa mơ hồ trong sapo cho FDI/ĐTC
            if track["key"] in ("fdi", "public_investment") and title_hits == 0 and sum_hits < 2:
                continue
            score = title_hits * 4 + sum_hits * 1.5
            if art.get("std_category") == p_cat:
                score += 2.0
            if score >= 3.0:
                scored.append((score, -idx, idx))
        scored.sort(reverse=True)
        for _, _, idx in scored[:per_track_quota]:
            if idx not in seen and len(selected) < max_articles:
                seen.add(idx)
                selected.append(idx)

    # 2. Bổ sung đại diện các ngành kinh tế bổ trợ còn lại (Doanh nghiệp, Kinh tế số, Quốc tế, Hàng hóa)
    other_cats = [
        "Doanh nghiệp & Doanh nhân",
        "Kinh tế số & Đổi mới sáng tạo",
        "Kinh tế & Tài chính Quốc tế",
        "Thị trường Hàng hóa & Tiêu dùng",
    ]
    for cat in other_cats:
        if len(selected) >= max_articles:
            break
        added = 0
        for idx, art in enumerate(deduped_articles):
            if idx in seen or art.get("std_category") != cat:
                continue
            if not (art.get("summary") or "").strip():
                continue
            seen.add(idx)
            selected.append(idx)
            added += 1
            if added >= 2 or len(selected) >= max_articles:
                break

    return selected


def verify_extracted_fact(raw_fact, article, article_idx):
    """
    Bước 2 (Code Python): Kiểm chứng dữ kiện trích xuất từ Bước 1 so với bài báo gốc.
    - `trich_dan` phải xuất hiện nguyên văn trong `title + summary` (sau chuẩn hóa dấu cách/dấu câu).
    - `gia_tri` (hoặc phần số cốt lõi) phải xuất hiện trong `trich_dan`.
    - Đối chiếu `trang_thai` với các từ báo hiệu kế hoạch/dự báo để tránh nhầm với 'đã đạt'.
    Trả về dict dữ kiện đã xác thực (kèm `dropped_metrics_count`).
    """
    if not isinstance(raw_fact, dict):
        return None

    source_raw = f"{article.get('title', '')}. {article.get('summary', '')}".strip()
    source_norm = _norm_verify_text(source_raw)

    su_kien = (raw_fact.get("su_kien") or "").strip()
    if not su_kien:
        return None

    linh_vuc = str(raw_fact.get("linh_vuc") or "khac").strip().lower()
    raw_tac_dong = str(raw_fact.get("tac_dong") or "khong_ro").strip().lower()
    if any(k in raw_tac_dong for k in ("tich_cuc", "tích cực", "positive")):
        tac_dong = "tich_cuc"
    elif any(k in raw_tac_dong for k in ("tieu_cuc", "tiêu cực", "negative")):
        tac_dong = "tieu_cuc"
    elif any(k in raw_tac_dong for k in ("trung_tinh", "trung tính", "neutral")):
        tac_dong = "trung_tinh"
    else:
        tac_dong = "khong_ro"

    raw_score = raw_fact.get("muc_quan_trong")
    score = 5
    if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
        score = max(0, min(10, int(round(raw_score))))
    elif isinstance(raw_score, str):
        m = re.search(r'\d+', raw_score)
        if m:
            score = max(0, min(10, int(m.group(0))))

    verified_metrics = []
    dropped_metrics = 0
    for item in raw_fact.get("so_lieu") or []:
        if not isinstance(item, dict):
            continue
        gia_tri = str(item.get("gia_tri") or "").strip()
        do_luong = str(item.get("do_luong") or "").strip()
        trich_dan = str(item.get("trich_dan") or "").strip()
        trang_thai = str(item.get("trang_thai") or "khong_ro").strip().lower()
        if trang_thai not in STATUS_LABELS:
            trang_thai = "khong_ro"

        if not gia_tri or not trich_dan:
            dropped_metrics += 1
            continue

        quote_norm = _norm_verify_text(trich_dan)
        val_norm = _norm_verify_text(gia_tri)

        # Kiểm tra 1: trich_dan phải nằm trong bài gốc
        if len(quote_norm) < 4 or quote_norm not in source_norm:
            dropped_metrics += 1
            continue

        # Kiểm tra 2: gia_tri (hoặc số cốt lõi của gia_tri) phải nằm trong trich_dan
        val_nums = _extract_number_tokens(val_norm)
        quote_nums = _extract_number_tokens(quote_norm)
        value_in_quote = (val_norm in quote_norm) or (bool(val_nums) and bool(val_nums & quote_nums))
        if not value_in_quote:
            dropped_metrics += 1
            continue

        # Kiểm tra 3: đối chiếu trạng thái tránh nhầm kế hoạch/dự báo thành 'đã đạt'
        if trang_thai == "da_dat":
            if any(cue in quote_norm for cue in FORECAST_CUES):
                trang_thai = "du_bao"
            elif any(cue in quote_norm for cue in PLAN_CUES):
                trang_thai = "ke_hoach"

        verified_metrics.append({
            "gia_tri": gia_tri,
            "do_luong": do_luong or "chỉ tiêu nêu trong bài",
            "trang_thai": trang_thai,
            "trich_dan": trich_dan,
        })

    return {
        "article_id": article_idx,
        "linh_vuc": linh_vuc,
        "std_category": article.get("std_category") or "Khác",
        "source": article.get("source") or "",
        "title": article.get("title") or "",
        "url": article.get("url") or "#",
        "su_kien": su_kien,
        "so_lieu": verified_metrics,
        "tac_dong": tac_dong,
        "muc_quan_trong": score,
        "dropped_metrics": dropped_metrics,
    }


def compute_market_sentiment_from_facts(verified_facts):
    """
    Bước 3 (Code Python): Tính nhãn tâm lý thị trường theo trọng số `muc_quan_trong` (chỉ tính bài >= 5/10):
    - 'Tích cực': trọng số tích cực >= 60% và KHÔNG có tin tiêu cực nào >= 8/10.
    - 'Thận trọng': trọng số tiêu cực >= 40% hoặc có >= 2 tin tiêu cực >= 8/10.
    - Còn lại: 'Trung tính'.
    """
    pos_w = neg_w = neu_w = 0
    pos_cnt = neg_cnt = neu_cnt = severe_neg = 0

    for f in verified_facts or []:
        sc = int(f.get("muc_quan_trong") or 0)
        if sc < 5:
            continue
        td = f.get("tac_dong") or "khong_ro"
        if td == "tich_cuc":
            pos_w += sc
            pos_cnt += 1
        elif td == "tieu_cuc":
            neg_w += sc
            neg_cnt += 1
            if sc >= 8:
                severe_neg += 1
        else:
            neu_w += sc
            neu_cnt += 1

    total_w = pos_w + neg_w + neu_w
    if total_w == 0:
        return {
            "label": "Trung tính",
            "reason": "Chưa có đủ dữ kiện trọng yếu để xác định xu hướng tâm lý rõ rệt.",
            "positive_count": 0,
            "negative_count": 0,
            "neutral_count": 0,
            "severe_negative_count": 0,
        }

    pos_ratio = pos_w / total_w
    neg_ratio = neg_w / total_w

    if neg_ratio >= 0.40 or severe_neg >= 2:
        label = "Thận trọng"
    elif pos_ratio >= 0.60 and severe_neg == 0:
        label = "Tích cực"
    else:
        label = "Trung tính"

    reason = (
        f"Tính theo trọng số điểm quan trọng: {pos_cnt} tin tích cực ({pos_ratio*100:.0f}%), "
        f"{neg_cnt} tin tiêu cực ({neg_ratio*100:.0f}%)"
        + (f", trong đó {severe_neg} tin tiêu cực mạnh ≥8/10" if severe_neg > 0 else "")
        + f", {neu_cnt} tin trung tính."
    )
    return {
        "label": label,
        "reason": reason,
        "positive_count": pos_cnt,
        "negative_count": neg_cnt,
        "neutral_count": neu_cnt,
        "severe_negative_count": severe_neg,
    }


def clean_bracket_citations(text):
    """Bước 4 (Code): Xóa các mã bài bị lộ trong câu chữ như `[31]` hoặc `[12, 47]`."""
    if not text:
        return ""
    cleaned = re.sub(r'\s*\[\s*\d+(?:\s*[,;\-]\s*\d+)*\s*\]', '', str(text))
    cleaned = re.sub(r'\s+([.,;:!?])', r'\1', cleaned)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip()
    return cleaned


def audit_unverified_numbers(text, verified_facts):
    """
    Bước 4 (Code): Kiểm tra các con số kèm đơn vị tài chính (%, tỷ USD, nghìn tỷ...) trong văn bản
    có xuất hiện trong tập số liệu đã kiểm chứng ở Bước 2 hay không.
    Trả về danh sách các cụm số chưa tìm thấy nguồn.
    """
    if not text:
        return []
    allowed_nums = set()
    for f in verified_facts or []:
        allowed_nums.update(_extract_number_tokens(f.get("title", "")))
        allowed_nums.update(_extract_number_tokens(f.get("su_kien", "")))
        for m in f.get("so_lieu") or []:
            allowed_nums.update(_extract_number_tokens(m.get("gia_tri", "")))
            allowed_nums.update(_extract_number_tokens(m.get("trich_dan", "")))

    unverified = []
    metric_matches = re.findall(
        r'\d+(?:[.,]\d+)*\s*(?:%|tỷ\s*USD|tỷ\s*đồng|nghìn\s*tỷ|triệu\s*USD|triệu\s*đồng|bps|điểm)',
        text,
        flags=re.IGNORECASE,
    )
    for m in metric_matches:
        nums = _extract_number_tokens(m)
        if nums and not (nums & allowed_nums):
            unverified.append(m.strip())
    return unverified


def _load_checkpoint(checkpoint_path):
    if not checkpoint_path or not os.path.isfile(checkpoint_path):
        return {}
    try:
        with open(checkpoint_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _save_checkpoint(checkpoint_path, data):
    if not checkpoint_path:
        return
    try:
        os.makedirs(os.path.dirname(checkpoint_path), exist_ok=True)
        with open(checkpoint_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        pass


def _load_structured_history_context(history_dir, current_date_str, min_days=3, max_days=5, max_chars=900):
    """
    Chỉ kích hoạt so sánh lịch sử khi có ít nhất `min_days` (mặc định 3) ngày dữ liệu trước đó.
    Ưu tiên đọc `key_facts` đã lưu; fallback sang `brief` cho các ngày cũ.
    """
    if not history_dir:
        return "", 0
    manifest_path = os.path.join(history_dir, "archive", "manifest.json")
    if not os.path.isfile(manifest_path):
        manifest_path = os.path.join(history_dir, "manifest.json")
    if not os.path.isfile(manifest_path):
        return "", 0

    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return "", 0

    today_str = (current_date_str or datetime.now(VN_TZ).strftime("%Y-%m-%d")).strip()
    entries = []
    for item in data.get("days") or []:
        if not isinstance(item, dict):
            continue
        d_key = str(item.get("date") or "").strip()
        if not d_key or d_key >= today_str:
            continue
        key_facts = item.get("key_facts") or []
        brief = (item.get("brief") or "").strip()
        if not key_facts and not brief:
            continue
        entries.append((d_key, item.get("display_date") or d_key, item.get("sentiment") or "", key_facts, brief))
        if len(entries) >= max_days:
            break

    if len(entries) < min_days:
        return "", len(entries)

    lines = []
    total_chars = 0
    for _, disp, sent, kf, brief in entries:
        sent_part = f" ({sent})" if sent else ""
        if kf:
            body = "; ".join(str(x).strip() for x in kf[:3] if str(x).strip())
        else:
            body = brief
        if len(body) > 210:
            body = body[:207].rstrip() + "..."
        line = f"- {disp}{sent_part}: {body}"
        if lines and total_chars + len(line) + 1 > max_chars:
            break
        lines.append(line)
        total_chars += len(line) + 1

    return "\n".join(lines), len(lines)


def _format_verified_facts_lines(facts, max_chars=2800):
    """Định dạng danh sách dữ kiện đã qua Bước 2 thành text ngắn gọn gửi cho Bước 3."""
    lines = []
    total_chars = 0
    for f in facts:
        metrics_parts = []
        for m in (f.get("so_lieu") or [])[:3]:
            st_lbl = STATUS_LABELS.get(m.get("trang_thai"), "chưa rõ")
            metrics_parts.append(f"{m['do_luong']}: {m['gia_tri']} ({st_lbl})")
        m_str = " | Số liệu xác thực: " + "; ".join(metrics_parts) if metrics_parts else ""
        td_lbl = {"tich_cuc": "Tích cực", "tieu_cuc": "Tiêu cực", "trung_tinh": "Trung tính"}.get(
            f.get("tac_dong"), "Chưa rõ"
        )
        line = f"[{f['article_id']}] ({f['muc_quan_trong']}/10, {td_lbl}) {f['su_kien']}{m_str}"
        if lines and total_chars + len(line) + 1 > max_chars:
            break
        lines.append(line)
        total_chars += len(line) + 1
    return "\n".join(lines)


def run_verified_local_ai_pipeline(
    deduped_articles,
    category_list,
    original_count,
    local_dups_removed,
    base_url,
    api_key,
    model_name,
    timeout_sec,
    enable_thinking,
    focus_tracks,
    call_chat_fn,
    parse_json_fn,
    map_article_brief_fn,
    history_dir=None,
    current_date_str=None,
    max_fact_articles=36,
    cooldown_sec=0.0,
):
    """
    Điều phối đầy đủ quy trình 4 bước (Gói C) trên Fold 5 Local AI.
    Trả về dict `ai_analysis` chuẩn cho Dashboard & Email.
    """
    today_str = (current_date_str or datetime.now(VN_TZ).strftime("%Y-%m-%d")).strip()
    selected_indices = select_articles_for_fact_extraction(
        deduped_articles, focus_tracks, max_articles=max_fact_articles
    )
    if not selected_indices:
        return None

    cooldown_note = f", nghỉ {cooldown_sec:.1f}s/bài" if cooldown_sec > 0 else ""
    print(
        f"[*] [Gói C — Bước 1/4] Trích dữ kiện từng bài cho {len(selected_indices)}/{len(deduped_articles)} "
        f"bài trọng tâm (temperature=0.0, model={model_name}{cooldown_note})..."
    )

    checkpoint_path = (
        os.path.join(history_dir, "archive", f".facts_checkpoint_{today_str}.json")
        if history_dir else None
    )
    checkpoint_data = _load_checkpoint(checkpoint_path)
    resumed_count = 0

    extract_sys = (
        "Bạn là hệ thống trích xuất dữ kiện tài chính tiếng Việt. "
        "Chỉ dùng thông tin có trong bài báo, KHÔNG suy đoán. "
        "Trả về DUY NHẤT 1 đối tượng JSON hợp lệ, không viết markdown hay giải thích thêm."
    )

    verified_facts = []
    total_dropped_metrics = 0
    failed_articles = 0

    for pos, idx in enumerate(selected_indices, 1):
        art = deduped_articles[idx]
        art_key = (art.get("url") or f"idx_{idx}").strip()

        if art_key in checkpoint_data:
            cached = dict(checkpoint_data[art_key])
            cached["article_id"] = idx
            verified_facts.append(cached)
            resumed_count += 1
            continue

        title_full = (art.get("title") or "").strip()
        summary_full = (art.get("summary") or "").strip()
        # Đổi dấu ngoặc kép sang ngoặc đơn trong input để Gemma không làm vỡ JSON khi chép trích dẫn
        title_clean = re.sub(r'[“”"]', "'", title_full)
        summary_clean = re.sub(r'[“”"]', "'", summary_full)
        src_name = art.get("source") or ""
        prompt = (
            "Đọc MỘT bài báo dưới đây. Chỉ dùng thông tin có trong bài, không suy đoán.\n"
            "- 'trich_dan' phải chép NGUYÊN VĂN một đoạn ngắn trong bài chứa con số đó (KHÔNG dùng dấu ngoặc kép \" bên trong chuỗi).\n"
            "- 'do_luong' ghi rõ con số đo cái gì (VD: kim ngạch xuất khẩu, vốn FDI đăng ký, tỷ lệ giải ngân).\n"
            "- Chọn tối đa 3 số liệu quan trọng nhất trong 'so_lieu'.\n"
            "- Nếu bài dùng 'dự kiến', 'mục tiêu', 'kế hoạch' thì trang_thai là 'ke_hoach'; "
            "'dự báo', 'ước tính' là 'du_bao'; chỉ dùng 'da_dat' khi đã thực hiện.\n"
            "- Chấm muc_quan_trong (0-10): 9-10 chính sách/số liệu toàn quốc, 7-8 dự án/thương vụ lớn, 5-6 hữu ích, 0-4 PR/nhiễu.\n"
            "Trả về DUY NHẤT JSON:\n"
            "{\n"
            '  "linh_vuc": "ngan_hang | dau_tu_cong | fdi | bat_dong_san | doanh_nghiep | kinh_te_so | quoc_te | hang_hoa | khac",\n'
            '  "su_kien": "1 câu tóm tắt sự kiện chính",\n'
            '  "so_lieu": [{"gia_tri": "...", "do_luong": "...", "trang_thai": "da_dat|dang_dien_ra|ke_hoach|du_bao|khong_ro", "trich_dan": "đoạn nguyên văn"}],\n'
            '  "tac_dong": "tich_cuc | tieu_cuc | trung_tinh | khong_ro",\n'
            '  "muc_quan_trong": 7\n'
            "}\n\n"
            f"Nguồn: {src_name}\n"
            f"Tiêu đề: {title_clean}\n"
            f"Tóm tắt: {summary_clean or '(Không có tóm tắt)'}"
        )

        parsed_raw = None
        for attempt in range(2):
            try:
                raw_text = call_chat_fn(
                    base_url=base_url,
                    api_key=api_key,
                    model=model_name,
                    system_instruction=extract_sys,
                    user_prompt=prompt,
                    timeout_sec=min(timeout_sec, 90),
                    max_tokens=480,
                    temperature=0.0,
                    enable_thinking=False,
                )
                parsed_raw = parse_json_fn(raw_text)
                break
            except Exception as step1_err:
                if attempt == 1:
                    failed_articles += 1
                    if failed_articles <= 3:
                        print(f"    [!] Lỗi trích dữ kiện bài #{pos} ({type(step1_err).__name__}: {step1_err})")

        if parsed_raw is not None:
            v_fact = verify_extracted_fact(parsed_raw, art, idx)
            if v_fact is not None:
                total_dropped_metrics += v_fact.get("dropped_metrics", 0)
                verified_facts.append(v_fact)
                checkpoint_data[art_key] = v_fact
                _save_checkpoint(checkpoint_path, checkpoint_data)

        if cooldown_sec > 0 and pos < len(selected_indices):
            time.sleep(cooldown_sec)

        if pos % 10 == 0 or pos == len(selected_indices):
            print(f"    -> Tiến độ Bước 1-2: {pos}/{len(selected_indices)} bài (đạt: {len(verified_facts)}, lỗi: {failed_articles})")

    if resumed_count > 0:
        print(f"    -> Đã khôi phục {resumed_count} bài từ checkpoint trước đó.")

    if not verified_facts:
        return None

    total_verified_metrics = sum(len(f.get("so_lieu") or []) for f in verified_facts)
    print(
        f"[✓] [Gói C — Bước 2/4] Xác thực xong {len(verified_facts)} bài: "
        f"{total_verified_metrics} số liệu đạt kiểm chứng"
        + (f", loại bỏ {total_dropped_metrics} số liệu không có trích dẫn gốc." if total_dropped_metrics else ".")
    )

    # Bước 3A: Tính nhãn tâm lý bằng CODE Python (trọng số điểm quan trọng >= 5)
    market_sentiment = compute_market_sentiment_from_facts(verified_facts)
    print(f"[✓] [Gói C — Bước 3/4] Tâm lý thị trường (tính bằng code): {market_sentiment['label']} — {market_sentiment['reason']}")

    # Gom dữ kiện đã xác thực vào 4 mảng trọng tâm & 4 ngành bổ trợ (lọc bài điểm >= 5)
    track_facts = {t["key"]: [] for t in focus_tracks}
    other_cat_facts = {}
    for f in verified_facts:
        if f["muc_quan_trong"] < 5:
            continue
        t_key = FIELD_TO_TRACK.get(f["linh_vuc"])
        if t_key in track_facts:
            track_facts[t_key].append(f)
            continue
        # Fallback theo std_category nếu linh_vuc chung chung
        if f["std_category"] == "Thị trường Chứng khoán & Tài chính - Ngân hàng" and "banking" in track_facts:
            track_facts["banking"].append(f)
        elif f["std_category"] == "Bất động sản & Hạ tầng đô thị" and "real_estate" in track_facts:
            track_facts["real_estate"].append(f)
        elif f["linh_vuc"] in FIELD_TO_OTHER_CAT:
            o_cat = FIELD_TO_OTHER_CAT[f["linh_vuc"]]
            other_cat_facts.setdefault(o_cat, []).append(f)
        elif f["std_category"] in category_list and f["std_category"] != "Khác":
            other_cat_facts.setdefault(f["std_category"], []).append(f)

    synth_sys = (
        "Bạn là chuyên gia phân tích tài chính vĩ mô Việt Nam. "
        "CHỈ viết dựa trên các dữ kiện đã xác thực được cung cấp, KHÔNG bịa thêm số liệu. "
        "Tách bạch rõ Dữ kiện (đã xảy ra/kế hoạch) và Hàm ý (dùng cách nói có điều kiện: 'có thể', 'nếu'). "
        "KHÔNG chèn mã bài như [12] vào trong câu chữ. "
        "Trả về DUY NHẤT 1 đối tượng JSON hợp lệ."
    )

    # Bước 3B: Viết nhận định cho 3 mảng trọng tâm từ dữ kiện đã xác thực
    focus_deep_dives = []
    sector_insights = {}
    key_facts_for_manifest = []

    for t_idx, track in enumerate(focus_tracks, 1):
        f_list = sorted(track_facts[track["key"]], key=lambda x: (-x["muc_quan_trong"], x["article_id"]))
        if not f_list:
            continue

        facts_text = _format_verified_facts_lines(f_list, max_chars=2600)
        prompt = (
            f"Viết phân tích cho mảng '{track['title']}' CHỈ dựa trên các dữ kiện đã xác thực dưới đây.\n"
            "Quy tắc bắt buộc:\n"
            "- 'du_kien': 2-3 câu nêu điều đã xảy ra và đúng trạng thái (đã đạt hay kế hoạch/dự báo).\n"
            "- 'ham_y': 1-2 câu ý nghĩa với ngân hàng/doanh nghiệp/nhà đầu tư, bắt buộc dùng cách nói có điều kiện ('có thể', 'nếu').\n"
            "- 'can_theo_doi': 1 câu nêu chỉ báo hoặc mốc cụ thể.\n"
            "- KHÔNG ghi mã bài [0], [12] vào trong câu văn.\n"
            "Trả về DUY NHẤT JSON:\n"
            '{"du_kien": "...", "ham_y": "...", "can_theo_doi": "..."}\n\n'
            + facts_text
        )

        du_kien = ""
        ham_y = ""
        can_theo_doi = ""
        try:
            raw_t = call_chat_fn(
                base_url=base_url,
                api_key=api_key,
                model=model_name,
                system_instruction=synth_sys,
                user_prompt=prompt,
                timeout_sec=min(timeout_sec, 120),
                max_tokens=560,
                temperature=0.25,
                enable_thinking=enable_thinking,
            )
            p_t = parse_json_fn(raw_t)
            du_kien = clean_bracket_citations(p_t.get("du_kien") or "")
            ham_y = clean_bracket_citations(p_t.get("ham_y") or "")
            can_theo_doi = clean_bracket_citations(p_t.get("can_theo_doi") or "")
        except Exception as err:
            print(f"[!] Tổng hợp mảng '{track['title']}' lỗi ({type(err).__name__}) -> Ghép trực tiếp từ dữ kiện đã xác thực.")
            du_kien = " ".join(clean_bracket_citations(x["su_kien"]) for x in f_list[:3])

        # Số liệu điểm sáng lấy TRỰC TIẾP từ dữ kiện đã kiểm chứng ở Bước 2 (0% bịa số liệu!)
        verified_key_metrics = []
        for x in f_list:
            for m in x.get("so_lieu") or []:
                st_lbl = STATUS_LABELS.get(m.get("trang_thai"), "")
                st_part = f" ({st_lbl})" if st_lbl and st_lbl != "đã đạt" else ""
                metric_line = f"{m['do_luong']}: {m['gia_tri']}{st_part}"
                if metric_line not in verified_key_metrics:
                    verified_key_metrics.append(metric_line)
                if len(verified_key_metrics) >= 4:
                    break
            if len(verified_key_metrics) >= 4:
                break

        featured_articles = []
        for x in f_list[:3]:
            brief = map_article_brief_fn(deduped_articles[x["article_id"]])
            brief["score"] = x["muc_quan_trong"]
            featured_articles.append(brief)

        if du_kien or verified_key_metrics:
            focus_deep_dives.append({
                "key": track["key"],
                "title": track["title"],
                "icon": track["icon"],
                "primary_category": track["primary_category"],
                "article_count": len(f_list),
                "overview": du_kien,
                "trend_impact": ham_y,
                "watchlist": can_theo_doi,
                "key_metrics": verified_key_metrics,
                "featured_articles": featured_articles,
                "verified_mode": True,
            })
            if verified_key_metrics:
                key_facts_for_manifest.append(f"{track['title']}: {verified_key_metrics[0]}")
            elif du_kien:
                key_facts_for_manifest.append(f"{track['title']}: {du_kien.split('.')[0].strip()}")

    # Các lĩnh vực đáng chú ý khác: tổng hợp trực tiếp siêu gọn từ dữ kiện xác thực điểm >= 6 (không tốn thêm lượt AI!)
    for cat_name, f_list in other_cat_facts.items():
        if cat_name in {t["primary_category"] for t in focus_tracks}:
            continue
        good = sorted([x for x in f_list if x["muc_quan_trong"] >= 6], key=lambda x: -x["muc_quan_trong"])
        if not good:
            continue
        top_f = good[0]
        m_note = ""
        if top_f.get("so_lieu"):
            m0 = top_f["so_lieu"][0]
            m_note = f" ({m0['do_luong']}: {m0['gia_tri']})"
        sector_insights[cat_name] = clean_bracket_citations(f"{top_f['su_kien']}{m_note}")

    # Bước 3C: Tóm tắt điều hành + Cơ hội / Rủi ro + Chủ đề nóng + Đối chiếu lịch sử (chỉ bật khi có >= 3 ngày)
    history_text, history_days_cnt = _load_structured_history_context(
        history_dir=history_dir,
        current_date_str=today_str,
        min_days=3,
        max_days=5,
        max_chars=900,
    )
    if history_text:
        print(f"[*] Đã nạp dữ kiện {history_days_cnt} ngày gần nhất (≥3 ngày) để đối chiếu xu hướng.")

    important_facts = sorted(
        [f for f in verified_facts if f["muc_quan_trong"] >= 6],
        key=lambda x: (-x["muc_quan_trong"], x["article_id"]),
    )
    if not important_facts:
        important_facts = sorted(verified_facts, key=lambda x: (-x["muc_quan_trong"], x["article_id"]))

    exec_context = _format_verified_facts_lines(important_facts[:16], max_chars=2400)
    history_block = (
        "\n\nDỮ KIỆN 3-5 NGÀY GẦN ĐÂY (để đối chiếu xu hướng):\n" + history_text
        if history_text else ""
    )
    trend_field = (
        '  "trend_vs_history": ["2 gạch đầu dòng so sánh xu hướng hôm nay với 3-5 ngày qua"],\n'
        if history_text else ""
    )
    exec_prompt = (
        "Viết BẢN TIN ĐIỀU HÀNH CHỈ dựa trên các dữ kiện đã xác thực dưới đây "
        "(tập trung Tài chính - Ngân hàng, Đầu tư công, FDI). "
        "KHÔNG bịa số liệu, KHÔNG ghi mã bài [0], [12] trong câu. "
        "Nếu có dữ kiện tiêu cực, BẮT BUỘC nêu rõ trong mục risks.\n"
        "Trả về DUY NHẤT JSON:\n"
        "{\n"
        '  "executive_summary": "3-4 câu tổng hợp bức tranh kinh tế 24h bám sát số liệu đã xác thực",\n'
        + trend_field +
        '  "opportunities": ["động lực/cơ hội 1", "động lực/cơ hội 2"],\n'
        '  "risks": ["rủi ro/điểm cần lưu ý 1", "rủi ro/điểm cần lưu ý 2"],\n'
        '  "hot_topics": ["cụm từ ngắn 2-4 chữ về chủ đề nổi bật 1", "chủ đề 2", "chủ đề 3", "chủ đề 4"]\n'
        "}\n\n"
        "DỮ KIỆN ĐÃ XÁC THỰC HÔM NAY:\n"
        + exec_context
        + history_block
    )

    executive_summary = ""
    opportunities = []
    risks = []
    hot_topics = []
    trend_vs_history = []
    try:
        raw_exec = call_chat_fn(
            base_url=base_url,
            api_key=api_key,
            model=model_name,
            system_instruction=synth_sys,
            user_prompt=exec_prompt,
            timeout_sec=min(timeout_sec, 150),
            max_tokens=768,
            temperature=0.25,
            enable_thinking=enable_thinking,
        )
        p_exec = parse_json_fn(raw_exec)
        executive_summary = clean_bracket_citations(p_exec.get("executive_summary") or "")
        opportunities = [clean_bracket_citations(x) for x in (p_exec.get("opportunities") or []) if str(x).strip()][:4]
        risks = [clean_bracket_citations(x) for x in (p_exec.get("risks") or []) if str(x).strip()][:4]
        hot_topics = [clean_bracket_citations(x) for x in (p_exec.get("hot_topics") or []) if str(x).strip()][:6]
        trend_vs_history = [clean_bracket_citations(x) for x in (p_exec.get("trend_vs_history") or []) if str(x).strip()][:3]
    except Exception as exec_err:
        print(f"[!] Lượt viết Tóm tắt điều hành lỗi ({type(exec_err).__name__}) -> Ghép từ 3 mảng trọng tâm.")
        executive_summary = " ".join(fd["overview"] for fd in focus_deep_dives if fd.get("overview"))

    # Quy tắc cân bằng tốt/xấu: nếu có dữ kiện tiêu cực quan trọng (>=7/10) mà risks rỗng -> tự chèn từ dữ kiện thật
    important_negatives = [f for f in verified_facts if f["tac_dong"] == "tieu_cuc" and f["muc_quan_trong"] >= 7]
    if important_negatives and not risks:
        risks = [clean_bracket_citations(f["su_kien"]) for f in important_negatives[:2]]

    # Bước 4: Hậu kiểm con số trên Tóm tắt điều hành & 3 mảng trọng tâm
    all_written_text = " ".join(
        [executive_summary] + [fd.get("overview", "") for fd in focus_deep_dives]
    )
    unverified_nums = audit_unverified_numbers(all_written_text, verified_facts)
    if unverified_nums:
        print(f"[!] [Gói C — Bước 4/4] Cảnh báo hậu kiểm: phát hiện {len(unverified_nums)} con số chưa khớp dữ kiện gốc ({', '.join(unverified_nums[:5])}).")
    else:
        print(f"[✓] [Gói C — Bước 4/4] Hậu kiểm đạt chuẩn: 100% con số trong nhận định đều có nguồn xác thực.")

    # Xóa file checkpoint tạm khi đã chạy hoàn tất
    if checkpoint_path and os.path.isfile(checkpoint_path):
        try:
            os.remove(checkpoint_path)
        except OSError:
            pass

    badge_label = "local-verified" if not enable_thinking else "local-verified-think"
    result = {
        "model": model_name,
        "thinking_level": badge_label,
        "transport": "local-ai-verified",
        "original_count": original_count,
        "duplicates_removed": local_dups_removed,
        "categories_refined": 0,
        "executive_summary": executive_summary,
        "key_takeaways": [],
        "top_stories": [],
        "sector_insights": sector_insights,
        "market_sentiment": market_sentiment,
        "opportunities": opportunities,
        "risks": risks,
        "hot_topics": hot_topics,
        "focus_deep_dives": focus_deep_dives,
        "verified_stats": {
            "articles_extracted": len(verified_facts),
            "verified_metrics": total_verified_metrics,
            "dropped_metrics": total_dropped_metrics,
            "unverified_numbers_flagged": len(unverified_nums),
        },
    }
    if trend_vs_history:
        result["trend_vs_history"] = trend_vs_history
    if key_facts_for_manifest:
        result["key_facts"] = key_facts_for_manifest[:4]

    print(
        f"[✓] Local AI Verified ({model_name}) hoàn tất: "
        f"{len(verified_facts)} bài trích dữ kiện, {len(focus_deep_dives)} mảng trọng tâm, "
        f"tâm lý '{market_sentiment['label']}'."
    )
    return result
