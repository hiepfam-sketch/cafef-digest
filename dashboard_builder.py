#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HTML Dashboard Generator for Financial News Digest (CafeF & Báo Đầu Tư)
Tạo dashboard HTML tương tác, hiện đại, hỗ trợ:
- Chế độ Sáng / Tối (Light / Dark mode)
- Chuyển đổi linh hoạt Font Chữ (Hiện đại Sans-serif / Times New Roman chuẩn tài chính)
- Tìm kiếm tức thì thời gian thực (Live Search & Highlight)
- Bộ lọc đa chiều: Theo Nguồn (CafeF / Báo Đầu Tư), theo 7 Trụ cột, theo Tin tiêu biểu (5-10 tin/mục)
- Chuyển đổi định dạng xem: Dạng Thẻ (Grid) / Dạng Danh sách gọn (List)
- Biểu đồ phân tích SVG thuần không phụ thuộc thư viện mạng
- 100% Offline & Tương thích hoàn hảo mọi thiết bị
"""

import os
import re
import sys
import json
import html
from datetime import datetime, timezone, timedelta

VN_TZ = timezone(timedelta(hours=7))
DEFAULT_ARCHIVE_RETENTION_DAYS = 365

_METRIC_HIGHLIGHT_RE = re.compile(
    r'(?<!\w)(\d{1,3}(?:[.,]\d+)*\s*(?:%|tỷ\s*USD|tỷ\s*đồng|nghìn\s*tỷ(?:\s*đồng)?|triệu\s*USD|triệu\s*đồng|triệu|điểm\s*cơ\s*bản|bps|điểm))',
    re.IGNORECASE,
)


def _highlight_key_numbers(escaped_text):
    """In đậm các con số, tỷ lệ %, giá trị tiền tệ trên văn bản đã html.escape."""
    if not escaped_text:
        return ""
    return _METRIC_HIGHLIGHT_RE.sub(r'<strong class="ai-metric-hl">\1</strong>', escaped_text)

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

_TOPIC_STOPWORDS = {
    "và", "của", "tại", "cho", "với", "trong", "các", "những", "về", "từ", "đến",
    "năm", "tháng", "ngày", "mới", "tăng", "giảm", "mạnh", "cao", "thấp", "việt", "nam",
    "kinh", "tế", "thị", "trường", "doanh", "nghiệp", "đầu", "tư", "tài", "chính",
}


def _match_topic_article_ids(topic, articles):
    """
    Khớp chủ đề nóng với danh sách mã bài (index trong `articles`):
    - Ưu tiên các bài thuộc 7 nhóm kinh tế (bỏ qua nhóm 'Khác' để tránh khớp nhầm tin đời sống/ẩm thực).
    - Khớp nguyên cụm trước; nếu cụm dài thì ưu tiên cụm 2 từ liên tiếp (bigram như 'tái cấu trúc', 'ngân hàng')
      thay vì tách từ đơn ngắn dễ dính lạc đề (VD: 'tái' dính 'phở tái').
    """
    if not topic or not articles:
        return []
    t_low = " ".join(str(topic).strip().lower().split())
    t_low = re.sub(r'[.,;:!?]+$', '', t_low).strip()
    if not t_low:
        return []

    def _search_pool(pool):
        # 1. Khớp nguyên cụm
        exact_ids = []
        for idx, art in pool:
            blob = f"{art.get('title', '')} {art.get('summary', '')}".lower()
            if t_low in blob:
                exact_ids.append(idx)
        if exact_ids:
            return exact_ids

        # 2. Tách cụm 2 từ liên tiếp (bigrams) có nghĩa
        words = [w for w in re.findall(r'[\w-]+', t_low) if len(w) >= 2]
        bigrams = []
        for i in range(len(words) - 1):
            w1, w2 = words[i], words[i + 1]
            if w1 in _TOPIC_STOPWORDS and w2 in _TOPIC_STOPWORDS:
                continue
            bigrams.append(f"{w1} {w2}")

        if bigrams:
            scored = []
            for idx, art in pool:
                blob = f"{art.get('title', '')} {art.get('summary', '')}".lower()
                hits = sum(
                    1 for bg in bigrams
                    if re.search(r'(?<!\w)' + re.escape(bg) + r'(?!\w)', blob)
                )
                if hits >= 1:
                    scored.append((hits, idx))
            if scored:
                scored.sort(key=lambda x: (-x[0], x[1]))
                return [idx for _, idx in scored]

        # 3. Fallback từ khóa dài (>= 4 ký tự, bỏ stopword) để không dính từ đơn ngắn
        tokens = [w for w in words if len(w) >= 4 and w not in _TOPIC_STOPWORDS]
        if not tokens:
            return []
        min_hits = 2 if len(tokens) >= 2 else 1
        scored = []
        for idx, art in pool:
            blob = f"{art.get('title', '')} {art.get('summary', '')}".lower()
            hits = sum(
                1 for tok in tokens
                if re.search(r'(?<!\w)' + re.escape(tok) + r'(?!\w)', blob)
            )
            if hits >= min_hits:
                scored.append((hits, idx))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [idx for _, idx in scored]

    econ_pool = [(i, a) for i, a in enumerate(articles) if a.get("std_category") != "Khác"]
    matched = _search_pool(econ_pool)
    if matched:
        return matched
    return _search_pool(list(enumerate(articles)))


def _sentiment_badge_meta(label):
    """Trả về (css_class, icon) cho nhãn tâm lý thị trường."""
    low = (label or "").strip().lower()
    if any(k in low for k in ("tích cực", "khả quan", "lạc quan", "positive")):
        return "sentiment-positive", "📈"
    if any(k in low for k in ("thận trọng", "tiêu cực", "rủi ro", "negative", "cautious")):
        return "sentiment-cautious", "⚠️"
    return "sentiment-neutral", "⚖️"


def _impact_badge_meta(label):
    """Trả về (css_class, icon) cho nhãn tác động của từng bài viết."""
    low = (label or "").strip().lower()
    if "tích cực" in low:
        return "impact-positive", "📈"
    if "tiêu cực" in low:
        return "impact-negative", "📉"
    return "impact-neutral", "➖"


def _build_ai_summary_html(ai_analysis, articles=None):
    """Tạo khối HTML 'Bản tin Nhận định Tổng hợp AI' duy nhất, gọn gàng ở đầu Dashboard."""
    if not ai_analysis or not isinstance(ai_analysis, dict):
        return ""

    exec_summary = (ai_analysis.get("executive_summary") or "").strip()
    takeaways = ai_analysis.get("key_takeaways") or []
    top_stories = ai_analysis.get("top_stories") or []
    sector_insights = ai_analysis.get("sector_insights") or {}
    focus_deep_dives = ai_analysis.get("focus_deep_dives") or []
    market_sentiment = ai_analysis.get("market_sentiment") or None
    opportunities = ai_analysis.get("opportunities") or []
    risks = ai_analysis.get("risks") or []
    hot_topics = ai_analysis.get("hot_topics") or []
    trend_vs_history = ai_analysis.get("trend_vs_history") or []

    if not any((exec_summary, takeaways, top_stories, sector_insights, focus_deep_dives)):
        return ""

    model_name = html.escape(str(ai_analysis.get("model") or "gemini-4-hydrogen"))
    thinking_lvl = html.escape(str(ai_analysis.get("thinking_level") or "low"))
    dups_removed = int(ai_analysis.get("duplicates_removed") or 0)
    cats_refined = int(ai_analysis.get("categories_refined") or 0)

    meta_badges = [f'<span class="ai-badge ai-badge-model">🤖 {model_name} • {thinking_lvl}</span>']
    if isinstance(market_sentiment, dict) and market_sentiment.get("label"):
        s_label = str(market_sentiment.get("label")).strip()
        s_cls, s_icon = _sentiment_badge_meta(s_label)
        meta_badges.append(
            f'<span class="ai-badge {s_cls}">{s_icon} Tâm lý: {html.escape(s_label)}</span>'
        )
    if dups_removed > 0:
        meta_badges.append(f'<span class="ai-badge ai-badge-clean">🧹 Đã lọc {dups_removed} tin trùng</span>')
    if cats_refined > 0:
        meta_badges.append(f'<span class="ai-badge ai-badge-clean">🏷️ Chuẩn hóa {cats_refined} chuyên mục</span>')

    # Thanh Chủ đề nóng: gắn sẵn mã bài khớp, ẩn hoàn toàn nếu không khớp bài nào
    hot_topics_html = ""
    if hot_topics:
        chips = []
        for topic in hot_topics:
            t_str = str(topic).strip()
            if not t_str:
                continue
            matched_ids = _match_topic_article_ids(t_str, articles) if articles is not None else []
            if articles is not None and not matched_ids:
                continue
            t_esc = html.escape(t_str)
            ids_str = ",".join(str(i) for i in matched_ids)
            cnt_badge = f' <span class="topic-cnt">{len(matched_ids)}</span>' if matched_ids else ""
            chips.append(
                f'<button type="button" class="ai-topic-chip" data-topic="{t_esc}" data-ids="{ids_str}" '
                f'onclick="filterByTopicChip(this)">#{t_esc}{cnt_badge}</button>'
            )
        if chips:
            hot_topics_html = f"""
            <div class="ai-topics-row">
                <span class="ai-topics-label">🏷️ Chủ đề nóng:</span>
                {''.join(chips)}
            </div>
            """

    # Khối Tóm tắt điều hành + Lý giải tâm lý + Đối chiếu 3-5 ngày gần đây
    sentiment_reason = ""
    if isinstance(market_sentiment, dict) and market_sentiment.get("reason"):
        sentiment_reason = (
            f'<div class="ai-sentiment-reason"><strong>Đánh giá tâm lý 24h:</strong> '
            f'{_highlight_key_numbers(html.escape(str(market_sentiment.get("reason"))))}</div>'
        )
    trend_history_html = ""
    if trend_vs_history:
        th_li = "".join(
            f"<li>{_highlight_key_numbers(html.escape(str(t)))}</li>"
            for t in trend_vs_history if str(t).strip()
        )
        if th_li:
            trend_history_html = f"""
            <div class="ai-trend-history">
                <div class="ai-trend-history-title">📈 So với những ngày gần đây:</div>
                <ul class="ai-trend-history-list">{th_li}</ul>
            </div>
            """
    exec_box_html = ""
    if exec_summary or sentiment_reason or trend_history_html:
        exec_formatted = _highlight_key_numbers(html.escape(exec_summary)).replace("\n", "<br>")
        exec_box_html = f"""
        <div class="ai-exec-box">
            {f'<div class="ai-exec-text"><strong>Tóm tắt điều hành:</strong> {exec_formatted}</div>' if exec_summary else ''}
            {sentiment_reason}
            {trend_history_html}
        </div>
        """

    # 2 cột Động lực & Cơ hội vs Rủi ro & Lưu ý
    opp_risk_html = ""
    if opportunities or risks:
        opp_li = "".join(f"<li>{html.escape(str(x))}</li>" for x in opportunities)
        risk_li = "".join(f"<li>{html.escape(str(x))}</li>" for x in risks)
        opp_risk_html = f"""
        <div class="ai-opp-risk-grid">
            {f'''
            <div class="ai-signal-box ai-signal-opp">
                <div class="ai-signal-title">🟢 Động lực &amp; Cơ hội</div>
                <ul class="ai-signal-list">{opp_li}</ul>
            </div>
            ''' if opp_li else ''}
            {f'''
            <div class="ai-signal-box ai-signal-risk">
                <div class="ai-signal-title">🔴 Rủi ro &amp; Điểm cần lưu ý</div>
                <ul class="ai-signal-list">{risk_li}</ul>
            </div>
            ''' if risk_li else ''}
        </div>
        """

    # Điểm nhấn chính (chỉ hiển thị ở chế độ nhẹ khi chưa có 3 thẻ Phân tích Chuyên sâu)
    takeaways_html = ""
    if takeaways and not focus_deep_dives:
        li_items = "".join(f"<li>{html.escape(str(t))}</li>" for t in takeaways)
        takeaways_html = f"""
        <div class="ai-block">
            <h3 class="ai-subtitle">📌 Điểm nhấn cốt lõi</h3>
            <ul class="ai-takeaways-list">
                {li_items}
            </ul>
        </div>
        """

    # 3 Thẻ Phân tích Chuyên sâu Trọng tâm (Ngân hàng, Đầu tư công, FDI)
    focus_html = ""
    if focus_deep_dives:
        focus_cards = ""
        for fd in focus_deep_dives:
            f_icon = html.escape(str(fd.get("icon") or "🎯"))
            f_title = html.escape(str(fd.get("title") or ""))
            f_cat = html.escape(str(fd.get("primary_category") or ""))
            f_cnt = int(fd.get("article_count") or 0)
            f_overview = html.escape(str(fd.get("overview") or ""))
            f_trend = html.escape(str(fd.get("trend_impact") or ""))
            f_watch = html.escape(str(fd.get("watchlist") or ""))
            f_metrics = fd.get("key_metrics") or []
            f_articles = fd.get("featured_articles") or []
            f_key = html.escape(str(fd.get("key") or "focus"))

            metrics_html = ""
            if f_metrics:
                m_li = "".join(f"<li>{html.escape(str(m))}</li>" for m in f_metrics)
                metrics_html = f"""
                <div class="ai-focus-sub">
                    <div class="ai-focus-label">📊 Số liệu &amp; Điểm sáng</div>
                    <ul class="ai-focus-metrics">{m_li}</ul>
                </div>
                """

            links_html = ""
            if f_articles:
                l_items = ""
                for fa in f_articles:
                    src = fa.get("source", "")
                    src_cls = "cafef" if src == "CafeF" else "baodautu"
                    raw_score = fa.get("score")
                    score_badge = ""
                    if isinstance(raw_score, (int, float)):
                        sc = int(round(raw_score))
                        sc_cls = "score-high" if sc >= 8 else "score-mid"
                        score_badge = f'<span class="ai-score-badge {sc_cls}" title="Điểm quan trọng tài chính (0-10)">{sc}/10</span> '
                    l_items += (
                        f'<li>{score_badge}<span class="badge-source {src_cls}">{html.escape(src)}</span> '
                        f'<a href="{html.escape(fa.get("url", "#"))}" target="_blank" rel="noopener noreferrer">'
                        f'{html.escape(fa.get("title", ""))}</a></li>'
                    )
                links_html = f"""
                <div class="ai-focus-sub">
                    <div class="ai-focus-label">🔗 Tin tiêu biểu</div>
                    <ul class="ai-focus-links">{l_items}</ul>
                </div>
                """

            cat_click = f'onclick="jumpToCategory(\'{f_cat}\')" title="Nhấn để lọc chuyên mục này"' if f_cat else ""
            is_verified = bool(fd.get("verified_mode"))
            fact_prefix = "<strong>📌 Dữ kiện:</strong> " if is_verified else ""
            implication_label = "💡 Hàm ý:" if is_verified else "Xu hướng &amp; Tác động:"
            focus_cards += f"""
            <div class="ai-focus-card ai-focus-{f_key}">
                <div class="ai-focus-head">
                    <button type="button" class="ai-focus-title-btn" {cat_click}>
                        <span>{f_icon}</span> <span>{f_title}</span>
                    </button>
                    {f'<span class="ai-focus-count">{f_cnt} bài</span>' if f_cnt else ''}
                </div>
                {f'<p class="ai-focus-overview">{fact_prefix}{_highlight_key_numbers(f_overview)}</p>' if f_overview else ''}
                {metrics_html}
                {f'<div class="ai-focus-trend"><strong>{implication_label}</strong> {f_trend}</div>' if f_trend else ''}
                {f'<div class="ai-focus-watch"><strong>👀 Cần theo dõi:</strong> {f_watch}</div>' if f_watch else ''}
                {links_html}
            </div>
            """

        focus_cnt = len(focus_deep_dives)
        focus_heading = (
            "🎯 Phân tích Chuyên sâu Trọng tâm: Ngân hàng, Đầu tư Công, FDI &amp; Bất động sản"
            if focus_cnt >= 4
            else "🎯 Phân tích Chuyên sâu Trọng tâm: Tài chính – Ngân hàng &amp; Đầu tư (ĐTC / FDI)"
        )
        focus_html = f"""
        <div class="ai-block">
            <div class="ai-focus-section-head">
                <h3 class="ai-subtitle" style="margin-bottom: 0;">{focus_heading}</h3>
                <button type="button" class="ai-focus-mobile-toggle" id="aiFocusMobileToggle" data-count="{focus_cnt}" aria-expanded="false" onclick="toggleAiFocusMobile()">
                    Xem chi tiết {focus_cnt} mảng ▼
                </button>
            </div>
            <div class="ai-focus-grid mobile-collapsed" id="aiFocusGrid">
                {focus_cards}
            </div>
        </div>
        """

    # Gộp gọn "Điểm tin các lĩnh vực khác" (5 ngành bổ trợ ngoài 3 mảng trọng tâm) vào ngay trong khối Nhận định
    other_sectors_html = ""
    if sector_insights:
        focus_primary_cats = {
            str(fd.get("primary_category") or "") for fd in focus_deep_dives
        }
        other_items = []
        for cat_name, insight_text in sector_insights.items():
            if cat_name in focus_primary_cats or cat_name == "Khác":
                continue
            txt = str(insight_text or "").strip()
            if not txt:
                continue
            icon = STANDARDIZED_CATEGORIES.get(cat_name, {}).get("icon", "📌")
            cat_esc = html.escape(cat_name)
            txt_esc = _highlight_key_numbers(html.escape(txt))
            other_items.append(
                f'<li><button type="button" class="ai-other-cat-btn" onclick="jumpToCategory(\'{cat_esc}\')" '
                f'title="Mở kho tin mục này">{icon} {cat_esc}:</button> {txt_esc}</li>'
            )
        if other_items:
            other_sectors_html = f"""
            <div class="ai-block ai-other-sectors-box">
                <h3 class="ai-subtitle">📌 Điểm tin các lĩnh vực đáng chú ý khác</h3>
                <ul class="ai-other-sectors-list">
                    {''.join(other_items)}
                </ul>
            </div>
            """

    # Top tin quan trọng nhất 24h (chỉ hiển thị ở chế độ nhẹ khi chưa có 3 thẻ Phân tích Chuyên sâu)
    top_stories_html = ""
    if top_stories and not focus_deep_dives:
        story_cards = ""
        for rank, st in enumerate(top_stories, 1):
            src = st.get("source", "")
            src_cls = "cafef" if src == "CafeF" else "baodautu"
            title_esc = html.escape(st.get("title", ""))
            url_esc = html.escape(st.get("url", "#"))
            reason_esc = html.escape(st.get("reason", ""))
            cat_esc = html.escape(st.get("std_category", ""))
            pub_esc = html.escape(st.get("pub_date_str", ""))
            impact = (st.get("impact") or "").strip()
            affected = html.escape((st.get("affected_sectors") or "").strip())

            impact_badge = ""
            if impact:
                imp_cls, imp_icon = _impact_badge_meta(impact)
                impact_badge = f'<span class="ai-impact-badge {imp_cls}">{imp_icon} {html.escape(impact)}</span>'

            affected_badge = f'<span class="ai-affected-tag">🎯 {affected}</span>' if affected else ""

            story_cards += f"""
            <div class="ai-story-item">
                <div class="ai-story-rank">{rank}</div>
                <div class="ai-story-body">
                    <div class="ai-story-meta">
                        <span class="badge-source {src_cls}">{html.escape(src)}</span>
                        {impact_badge}
                        {affected_badge}
                        {f'<span class="ai-story-cat">{cat_esc}</span>' if cat_esc and not affected_badge else ''}
                        {f'<span class="ai-story-time">{pub_esc}</span>' if pub_esc else ''}
                    </div>
                    <a class="ai-story-link" href="{url_esc}" target="_blank" rel="noopener noreferrer">{title_esc}</a>
                    {f'<p class="ai-story-reason">{reason_esc}</p>' if reason_esc else ''}
                </div>
            </div>
            """
        top_stories_html = f"""
        <div class="ai-block">
            <h3 class="ai-subtitle">🔥 Top tin quan trọng nhất 24h</h3>
            <div class="ai-stories-grid">
                {story_cards}
            </div>
        </div>
        """

    card_heading = (
        "BẢN TIN NHẬN ĐỊNH TỔNG HỢP AI"
        if focus_deep_dives
        else "TÓM TẮT &amp; ĐIỂM NHẤN AI"
    )

    return f"""
        <!-- AI EXECUTIVE SUMMARY & HIGHLIGHTS -->
        <section class="ai-summary-card" id="aiSummarySection">
            <div class="ai-card-header">
                <div class="ai-title-wrap">
                    <span class="ai-sparkle">✨</span>
                    <div>
                        <h2 class="ai-card-title">{card_heading}</h2>
                        <div class="ai-badges-row">{''.join(meta_badges)}</div>
                    </div>
                </div>
                <button type="button" class="ai-collapse-btn" id="aiCollapseBtn" aria-expanded="true" onclick="toggleAiSummary()" title="Thu gọn / Mở rộng khối AI">
                    Thu gọn ▲
                </button>
            </div>
            <div class="ai-card-body" id="aiSummaryBody">
                {hot_topics_html}
                {exec_box_html}
                {opp_risk_html}
                {focus_html}
                {other_sectors_html}
                {takeaways_html}
                {top_stories_html}
                <div class="ai-disclaimer">
                    ℹ️ Nhận định do AI tổng hợp tự động từ tin 24h, có thể có sai sót — vui lòng bấm link bài nguồn để kiểm chứng.
                </div>
            </div>
        </section>
    """


def generate_html_dashboard(
    articles,
    cafef_count=None,
    baodautu_count=None,
    generated_time=None,
    default_font="times",
    ai_analysis=None,
    crawl_meta=None,
):
    """
    Sinh mã HTML hoàn chỉnh cho Dashboard tài chính tổng hợp (bố cục gọn 2 phần):
    - Phần 1: 4 thẻ KPI + 1 khối Bản tin Nhận định Tổng hợp duy nhất.
    - Phần 2: Kho tin gốc 24h (1 danh sách phẳng duy nhất, thu gọn mặc định khi AI chạy thành công).
    100% self-contained, không phụ thuộc internet/CDN, tối ưu mọi thiết bị.
    """
    now = generated_time or datetime.now(VN_TZ)
    total_articles = len(articles)
    meta = crawl_meta if isinstance(crawl_meta, dict) else {}

    if cafef_count is None:
        cafef_count = sum(1 for a in articles if a.get('source') == 'CafeF')
    if baodautu_count is None:
        baodautu_count = sum(1 for a in articles if a.get('source') == 'Báo Đầu Tư')

    date_iso = now.strftime('%Y-%m-%d')
    date_display = now.strftime('%d/%m/%Y')
    datetime_display = now.strftime('%H:%M:%S • %d/%m/%Y')

    # Ánh xạ điểm quan trọng AI (0-10) theo URL nếu đã có chấm điểm từ 3 mảng trọng tâm
    score_by_url = {}
    if isinstance(ai_analysis, dict):
        for fd in ai_analysis.get("focus_deep_dives") or []:
            for fa in fd.get("featured_articles") or []:
                u = (fa.get("url") or "").strip()
                sc = fa.get("score")
                if u and isinstance(sc, (int, float)):
                    score_by_url[u] = max(score_by_url.get(u, -1), int(round(sc)))
    has_ai_scores = bool(score_by_url)

    # Thống kê số lượng theo chuyên mục
    grouped_counts = {cat: 0 for cat in STANDARDIZED_CATEGORIES}
    for a in articles:
        cat = a.get('std_category') or "Khác"
        grouped_counts[cat] = grouped_counts.get(cat, 0) + 1

    cat_stats = []
    for cat, cnt in grouped_counts.items():
        cat_stats.append({
            'name': cat,
            'icon': STANDARDIZED_CATEGORIES.get(cat, {}).get('icon', '📌'),
            'total': cnt,
        })

    non_other_total = sum(s['total'] for s in cat_stats if s['name'] != 'Khác')
    core_cats = [s for s in cat_stats if s['name'] != 'Khác']
    top_cat = max(core_cats, key=lambda x: x['total']) if core_cats else None
    top_cat_name = top_cat['name'] if top_cat and top_cat['total'] > 0 else "N/A"
    top_cat_count = top_cat['total'] if top_cat else 0

    # Khối Bản tin Nhận định Tổng hợp AI (gắn sẵn mã bài cho chip Chủ đề nóng)
    ai_summary_html = _build_ai_summary_html(ai_analysis, articles=articles)
    raw_news_default_open = not bool(ai_summary_html)

    # Banner cảnh báo độ phủ 24h & trạng thái AI lỗi (A3)
    status_banners = []
    if meta.get("is_incomplete_24h"):
        oldest_str = html.escape(str(meta.get("oldest_pub_date") or "không rõ"))
        cov_h = meta.get("coverage_hours")
        cov_note = f" (bài cũ nhất lúc {oldest_str}, mới phủ khoảng {cov_h} giờ)" if cov_h is not None else ""
        status_banners.append(
            f'<div class="status-banner banner-warn" role="status">'
            f'⚠️ <strong>Dữ liệu chưa đủ 24 giờ</strong>{cov_note}. Có thể nguồn báo đang cập nhật chậm hoặc gặp gián đoạn mạng.'
            f'</div>'
        )
    if meta.get("ai_failed"):
        status_banners.append(
            '<div class="status-banner banner-error" role="status">'
            '⚠️ <strong>Hôm nay AI không chạy được</strong> — đang mở sẵn danh sách tin gốc mới nhất từ CafeF &amp; Báo Đầu Tư.'
            '</div>'
        )
    status_banners_html = "\n        ".join(status_banners)

    # Thẻ KPI thứ 4: Tâm lý thị trường (nếu có AI) hoặc Lĩnh vực sôi động nhất
    ms = (ai_analysis or {}).get("market_sentiment") if isinstance(ai_analysis, dict) else None
    if isinstance(ms, dict) and ms.get("label"):
        s_label = str(ms.get("label")).strip()
        _, s_icon = _sentiment_badge_meta(s_label)
        pos_c = ms.get("positive_count")
        neg_c = ms.get("negative_count")
        if isinstance(pos_c, int) and isinstance(neg_c, int):
            sent_footer = f"{pos_c} tích cực · {neg_c} tiêu cực"
        else:
            sent_footer = "Tổng hợp từ dữ liệu kinh tế 24h"
        kpi4_html = f"""
            <div class="metric-card">
                <div class="metric-header">
                    <span class="metric-label">Tâm lý thị trường 24h</span>
                    <span class="metric-icon">{s_icon}</span>
                </div>
                <div class="metric-value" style="font-size: 24px; margin-top: 2px;">{html.escape(s_label)}</div>
                <div class="metric-footer">{sent_footer}</div>
            </div>
        """
    else:
        kpi4_html = f"""
            <div class="metric-card">
                <div class="metric-header">
                    <span class="metric-label">Lĩnh vực sôi động nhất</span>
                    <span class="metric-icon">🏆</span>
                </div>
                <div class="metric-value" style="font-size: 22px; margin-top: 4px;">{top_cat_count} <span style="font-size:14px; font-weight:normal;">bài</span></div>
                <div class="metric-footer" style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">{html.escape(top_cat_name)}</div>
            </div>
        """

    # Sắp xếp bài viết cho Kho tin gốc phẳng: ưu tiên bài có điểm AI cao, sau đó mới nhất trước
    indexed_articles = list(enumerate(articles))
    if has_ai_scores:
        indexed_articles.sort(
            key=lambda pair: (score_by_url.get((pair[1].get('url') or '').strip(), -1), -pair[0]),
            reverse=True,
        )

    flat_cards_html = ""
    for idx, item in indexed_articles:
        cat = item.get('std_category') or "Khác"
        is_other = (cat == "Khác")
        icon = STANDARDIZED_CATEGORIES.get(cat, {}).get("icon", "📌")
        src = item.get('source', 'Tin tức')
        src_class = "cafef" if src == "CafeF" else "baodautu"
        src_badge_text = "CafeF" if src == "CafeF" else "Báo Đầu Tư"
        item_url = (item.get('url') or '#').strip()
        ai_score = score_by_url.get(item_url)

        pub_date_val = item.get('pub_date')
        pub_date_str = ""
        pub_date_iso = ""
        if pub_date_val:
            if isinstance(pub_date_val, datetime):
                pub_date_str = pub_date_val.strftime('%H:%M • %d/%m')
                pub_date_iso = pub_date_val.isoformat()
            elif isinstance(pub_date_val, str):
                try:
                    dt = datetime.fromisoformat(pub_date_val.replace('Z', '+00:00'))
                    pub_date_str = dt.astimezone(VN_TZ).strftime('%H:%M • %d/%m')
                    pub_date_iso = pub_date_val
                except Exception:
                    pub_date_str = pub_date_val[:16]
                    pub_date_iso = pub_date_val

        title_clean = html.escape(item.get('title', ''))
        summary_clean = html.escape(item.get('summary', ''))
        url_clean = html.escape(item_url)
        cat_clean = html.escape(cat)

        score_badge = ""
        if ai_score is not None:
            sc_cls = "score-high" if ai_score >= 8 else "score-mid"
            score_badge = f'<span class="ai-score-badge {sc_cls}" title="Điểm quan trọng AI (0-10)">⭐ {ai_score}/10</span>'

        flat_cards_html += f"""
            <article class="news-card {'is-featured' if ai_score is not None else 'is-regular'}"
                     data-article-id="{idx}"
                     data-source="{src}"
                     data-category="{cat_clean}"
                     data-is-other="{'true' if is_other else 'false'}"
                     data-score="{ai_score if ai_score is not None else -1}"
                     data-title="{title_clean.lower()}"
                     data-summary="{summary_clean.lower()}">
                <div class="card-header">
                    <div class="card-badges">
                        <span class="badge-source {src_class}">{src_badge_text}</span>
                        {score_badge}
                    </div>
                    {f'<span class="badge-time" title="{pub_date_iso}"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg> {pub_date_str}</span>' if pub_date_str else ''}
                </div>
                <h3 class="card-title">
                    <a href="{url_clean}" target="_blank" rel="noopener noreferrer">
                        {title_clean}
                    </a>
                </h3>
                {f'<p class="card-summary">{summary_clean}</p>' if summary_clean else ''}
                <div class="card-footer">
                    <span class="card-category-tag">{icon} {cat_clean}</span>
                    <button class="btn-copy-link" data-url="{url_clean}" onclick="copyArticleLink(this)" title="Sao chép liên kết">
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>
                        <span>Copy</span>
                    </button>
                </div>
            </article>
        """

    # Category pills trong Kho tin gốc (ẩn "Khác" khỏi chế độ Tất cả, nhưng vẫn có nút riêng để xem)
    cat_filter_pills = f"""
    <button type="button" class="filter-pill active" data-cat="all">
        Tất cả kinh tế <span class="pill-cnt">{non_other_total if non_other_total > 0 else total_articles}</span>
    </button>
    """
    for s in cat_stats:
        if s['total'] == 0:
            continue
        cat_filter_pills += f"""
        <button type="button" class="filter-pill" data-cat="{html.escape(s['name'])}">
            {s['icon']} {html.escape(s['name'])} <span class="pill-cnt">{s['total']}</span>
        </button>
        """

    is_times_default = (default_font == "times")
    body_font_class = "font-times" if is_times_default else "font-sans"

    # HTML Template
    full_html = f"""<!DOCTYPE html>
<html lang="vi" data-theme="light" data-report-date="{date_iso}">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="description" content="Dashboard tổng hợp bản tin kinh tế, tài chính, chứng khoán, bất động sản và đầu tư 24H từ CafeF và Báo Đầu Tư.">
    <link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>📰</text></svg>">
    <title>Dashboard Bản Tin Kinh Tế & Đầu Tư 24H ({date_display}) | CafeF & Báo Đầu Tư</title>
    <style>
        /* CSS RESET & VARIABLES */
        *, *::before, *::after {{
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }}

        :root {{
            --font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            --font-times: "Times New Roman", Times, Georgia, serif;
            
            --bg-page: #f8fafc;
            --bg-surface: #ffffff;
            --bg-surface-elevated: #f1f5f9;
            --bg-surface-alt: #f8fafc;
            --text-primary: #0f172a;
            --text-secondary: #475569;
            --text-muted: #64748b;
            --border-subtle: #e2e8f0;
            --border-strong: #cbd5e1;
            
            --brand-primary: #0f4c81;
            --brand-on-primary: #ffffff;
            --brand-primary-light: #e0f2fe;
            --brand-primary-hover: #0a365c;
            
            --cafef-blue: #0284c7;
            --cafef-text-accessible: #0369a1;
            --cafef-bg: #e0f2fe;
            --cafef-text: #0369a1;
            
            --baodautu-red: #dc2626;
            --baodautu-bg: #fee2e2;
            --baodautu-text: #b91c1c;

            --gold-accent: #d97706;
            --gold-bg: #fef3c7;
            --gold-text: #92400e;

            --shadow-sm: 0 1px 3px 0 rgb(0 0 0 / 0.06), 0 1px 2px -1px rgb(0 0 0 / 0.06);
            --shadow-md: 0 4px 6px -1px rgb(0 0 0 / 0.08), 0 2px 4px -2px rgb(0 0 0 / 0.06);
            --shadow-lg: 0 10px 15px -3px rgb(0 0 0 / 0.08), 0 4px 6px -4px rgb(0 0 0 / 0.04);
            
            --radius-sm: 6px;
            --radius-md: 10px;
            --radius-lg: 16px;
            --radius-full: 9999px;
            
            --transition-fast: 0.15s ease;
            --transition-normal: 0.25s ease;
        }}

        [data-theme="dark"] {{
            --bg-page: #0b1120;
            --bg-surface: #1e293b;
            --bg-surface-elevated: #334155;
            --bg-surface-alt: #172033;
            --text-primary: #f8fafc;
            --text-secondary: #cbd5e1;
            --text-muted: #94a3b8;
            --border-subtle: #334155;
            --border-strong: #475569;
            
            --brand-primary: #38bdf8;
            --brand-on-primary: #0b1120;
            --brand-primary-light: #0369a1;
            --brand-primary-hover: #7dd3fc;
            
            --cafef-blue: #38bdf8;
            --cafef-text-accessible: #38bdf8;
            --cafef-bg: rgba(56, 189, 248, 0.15);
            --cafef-text: #7dd3fc;
            
            --baodautu-red: #f87171;
            --baodautu-bg: rgba(248, 113, 113, 0.15);
            --baodautu-text: #fca5a5;

            --gold-accent: #fbbf24;
            --gold-bg: rgba(251, 191, 36, 0.15);
            --gold-text: #fde68a;

            --shadow-sm: 0 1px 3px 0 rgb(0 0 0 / 0.3);
            --shadow-md: 0 4px 6px -1px rgb(0 0 0 / 0.4);
            --shadow-lg: 0 10px 15px -3px rgb(0 0 0 / 0.5);
        }}

        body {{
            background-color: var(--bg-page);
            color: var(--text-primary);
            line-height: 1.5;
            overflow-x: hidden;
            -webkit-font-smoothing: antialiased;
            transition: background-color var(--transition-normal), color var(--transition-normal);
        }}

        /* FONT SELECTIONS */
        body.font-sans {{
            font-family: var(--font-sans);
            font-size: 14.5px;
        }}

        body.font-times {{
            font-family: var(--font-times);
            font-size: 16px;
        }}

        body.font-times .card-title {{
            font-size: 17.5px;
            line-height: 1.35;
        }}

        body.font-times .card-summary {{
            font-size: 15px;
            line-height: 1.6;
        }}

        /* APP CONTAINER */
        .app-container {{
            max-width: 1360px;
            margin: 0 auto;
            padding: 24px 20px 60px;
        }}

        /* HEADER */
        .app-header {{
            background: linear-gradient(135deg, #0f4c81 0%, #1e3a8a 50%, #0369a1 100%);
            border-radius: var(--radius-lg);
            padding: 32px 36px;
            color: #ffffff;
            margin-bottom: 24px;
            box-shadow: 0 12px 24px -6px rgba(15, 76, 129, 0.25);
            position: relative;
            overflow: hidden;
        }}

        .app-header::after {{
            content: "";
            position: absolute;
            top: -50%;
            right: -10%;
            width: 400px;
            height: 400px;
            background: radial-gradient(circle, rgba(255, 255, 255, 0.1) 0%, transparent 70%);
            border-radius: 50%;
            pointer-events: none;
        }}

        .header-top {{
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            flex-wrap: wrap;
            gap: 16px;
            margin-bottom: 20px;
        }}

        .brand-block {{
            display: flex;
            align-items: center;
            gap: 14px;
        }}

        .brand-logo-icon {{
            font-size: 38px;
            background: rgba(255, 255, 255, 0.15);
            padding: 8px 12px;
            border-radius: var(--radius-md);
            backdrop-filter: blur(8px);
            border: 1px solid rgba(255, 255, 255, 0.2);
        }}

        .header-title-box h1 {{
            font-size: 26px;
            font-weight: 800;
            letter-spacing: -0.5px;
            line-height: 1.2;
            margin-bottom: 4px;
        }}

        .header-title-box p {{
            font-size: 15px;
            color: rgba(255, 255, 255, 0.88);
            font-weight: 400;
        }}

        .header-actions {{
            display: flex;
            align-items: center;
            gap: 10px;
            flex-wrap: wrap;
        }}

        .header-btn {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 8px 14px;
            background: rgba(255, 255, 255, 0.15);
            border: 1px solid rgba(255, 255, 255, 0.25);
            border-radius: var(--radius-full);
            color: #ffffff;
            font-size: 13px;
            font-weight: 600;
            cursor: pointer;
            backdrop-filter: blur(8px);
            transition: all var(--transition-fast);
        }}

        .header-btn:hover {{
            background: rgba(255, 255, 255, 0.25);
            transform: translateY(-1px);
        }}

        /* HISTORY ARCHIVE NAVIGATOR */
        .history-nav {{
            display: inline-flex;
            align-items: center;
            gap: 4px;
            background: rgba(255, 255, 255, 0.16);
            border: 1px solid rgba(255, 255, 255, 0.3);
            border-radius: var(--radius-full);
            padding: 3px 6px;
            backdrop-filter: blur(8px);
        }}

        .history-step-btn {{
            background: transparent;
            border: none;
            color: #ffffff;
            width: 26px;
            height: 26px;
            border-radius: 50%;
            font-size: 11px;
            font-weight: 700;
            cursor: pointer;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            transition: background-color var(--transition-fast);
        }}

        .history-step-btn:hover:not(:disabled) {{
            background: rgba(255, 255, 255, 0.22);
        }}

        .history-step-btn:disabled {{
            opacity: 0.38;
            cursor: not-allowed;
        }}

        .history-select {{
            background: transparent;
            border: none;
            color: #ffffff;
            font-family: inherit;
            font-size: 13px;
            font-weight: 600;
            padding: 3px 6px;
            cursor: pointer;
            outline: none;
            max-width: 240px;
        }}

        .history-select option {{
            background-color: #ffffff;
            color: #0f172a;
        }}

        .archive-banner {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 10px;
            background-color: var(--gold-bg);
            color: var(--gold-text);
            border: 1px solid var(--gold-accent);
            border-radius: var(--radius-md);
            padding: 10px 16px;
            margin-bottom: 18px;
            font-size: 14px;
            font-weight: 600;
        }}

        .archive-latest-link {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 5px 12px;
            border-radius: var(--radius-full);
            background-color: var(--brand-primary);
            color: var(--brand-on-primary);
            text-decoration: none;
            font-size: 13px;
            font-weight: 700;
            transition: opacity var(--transition-fast);
        }}

        .archive-latest-link:hover {{
            opacity: 0.9;
        }}

        .header-meta-bar {{
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 18px;
            padding-top: 18px;
            border-top: 1px solid rgba(255, 255, 255, 0.18);
            font-size: 14px;
            color: rgba(255, 255, 255, 0.9);
        }}

        .meta-pill {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
        }}

        .meta-pill strong {{
            color: #ffffff;
            font-weight: 700;
        }}

        /* KPI METRICS GRID */
        .metrics-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 16px;
            margin-bottom: 24px;
        }}

        .metric-card {{
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-md);
            padding: 18px 20px;
            box-shadow: var(--shadow-sm);
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            transition: transform var(--transition-fast), box-shadow var(--transition-fast);
        }}

        .metric-card:hover {{
            transform: translateY(-2px);
            box-shadow: var(--shadow-md);
        }}

        .metric-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 8px;
        }}

        .metric-label {{
            font-size: 13px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            color: var(--text-muted);
        }}

        .metric-icon {{
            font-size: 20px;
        }}

        .metric-value {{
            font-size: 30px;
            font-weight: 800;
            color: var(--text-primary);
            line-height: 1.1;
            margin-bottom: 4px;
        }}

        .metric-footer {{
            font-size: 12px;
            color: var(--text-secondary);
        }}

        /* ANALYTICS SECTION (CHART) */
        .analytics-card {{
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-md);
            padding: 22px 24px;
            margin-bottom: 28px;
            box-shadow: var(--shadow-sm);
        }}

        .analytics-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 18px;
            flex-wrap: wrap;
            gap: 12px;
        }}

        .analytics-title {{
            font-size: 17px;
            font-weight: 700;
            display: flex;
            align-items: center;
            gap: 8px;
            color: var(--text-primary);
        }}

        .chart-legend {{
            display: flex;
            align-items: center;
            gap: 16px;
            font-size: 13px;
            font-weight: 600;
        }}

        .legend-item {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
        }}

        .legend-dot {{
            width: 12px;
            height: 12px;
            border-radius: 3px;
        }}

        .legend-dot.cafef {{ background-color: var(--cafef-blue); }}
        .legend-dot.baodautu {{ background-color: var(--baodautu-red); }}

        /* CHART ROWS */
        .chart-rows-container {{
            display: flex;
            flex-direction: column;
            gap: 12px;
        }}

        .chart-row {{
            display: grid;
            grid-template-columns: minmax(280px, 340px) 1fr;
            align-items: center;
            gap: 16px;
        }}

        @media (max-width: 800px) {{
            .chart-row {{
                grid-template-columns: 1fr;
                gap: 6px;
            }}
        }}

        .chart-label {{
            display: flex;
            align-items: center;
            gap: 8px;
            min-width: 0;
            font-size: 14px;
            font-weight: 600;
            color: var(--text-secondary);
        }}

        .chart-label > span:last-child {{
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }}

        .chart-icon {{
            font-size: 16px;
            flex-shrink: 0;
        }}

        .chart-bar-container {{
            display: flex;
            align-items: center;
            gap: 12px;
        }}

        .chart-bar-outer {{
            height: 22px;
            background-color: var(--bg-surface-elevated);
            border-radius: var(--radius-sm);
            overflow: hidden;
            display: flex;
            min-width: 40px;
            transition: width var(--transition-normal);
        }}

        .chart-bar-segment {{
            height: 100%;
            transition: opacity var(--transition-fast);
        }}

        .chart-bar-segment:hover {{
            opacity: 0.85;
        }}

        .chart-bar-segment.cafef {{
            background-color: var(--cafef-blue);
        }}

        .chart-bar-segment.baodautu {{
            background-color: var(--baodautu-red);
        }}

        .chart-values {{
            font-size: 13px;
            white-space: nowrap;
            color: var(--text-muted);
        }}

        .chart-values .val-total {{
            color: var(--text-primary);
        }}

        .text-cafef {{ color: var(--cafef-text-accessible); font-weight: 600; }}
        .text-baodautu {{ color: var(--baodautu-red); font-weight: 600; }}

        /* FILTER TOOLBAR */
        .toolbar-sticky {{
            position: sticky;
            top: 8px;
            z-index: 100;
            margin-bottom: 24px;
            max-width: 100%;
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-md);
            padding: 10px 14px;
            box-shadow: var(--shadow-md);
            display: flex;
            flex-direction: column;
            gap: 8px;
            backdrop-filter: blur(12px);
        }}

        .toolbar-main {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            flex-wrap: wrap;
            max-width: 100%;
        }}

        .search-box-wrap {{
            position: relative;
            flex: 1 1 240px;
            min-width: 0;
            max-width: 100%;
        }}

        .search-icon {{
            position: absolute;
            left: 13px;
            top: 50%;
            transform: translateY(-50%);
            color: var(--text-muted);
            pointer-events: none;
        }}

        .search-input {{
            width: 100%;
            padding: 8px 34px 8px 36px;
            font-size: 13.5px;
            font-family: inherit;
            border: 1px solid var(--border-strong);
            border-radius: var(--radius-full);
            background-color: var(--bg-surface-alt);
            color: var(--text-primary);
            transition: all var(--transition-fast);
        }}

        .search-input:focus {{
            outline: none;
            border-color: var(--brand-primary);
            box-shadow: 0 0 0 3px var(--brand-primary-light);
            background-color: var(--bg-surface);
        }}

        .search-clear-btn {{
            position: absolute;
            right: 12px;
            top: 50%;
            transform: translateY(-50%);
            background: none;
            border: none;
            color: var(--text-muted);
            cursor: pointer;
            font-size: 16px;
            display: none;
        }}

        .search-clear-btn.active {{
            display: block;
        }}

        .filter-group-source {{
            display: flex;
            align-items: center;
            gap: 4px;
            background-color: var(--bg-surface-elevated);
            padding: 4px;
            border-radius: var(--radius-full);
        }}

        .source-btn {{
            border: none;
            background: none;
            padding: 6px 14px;
            border-radius: var(--radius-full);
            font-size: 13px;
            font-weight: 600;
            color: var(--text-secondary);
            cursor: pointer;
            transition: all var(--transition-fast);
        }}

        .source-btn.active {{
            background-color: var(--bg-surface);
            color: var(--text-primary);
            box-shadow: var(--shadow-sm);
        }}

        .source-btn.cafef-btn.active {{
            color: var(--cafef-text);
            background-color: var(--cafef-bg);
        }}

        .source-btn.bdt-btn.active {{
            color: var(--baodautu-text);
            background-color: var(--baodautu-bg);
        }}

        .filter-group-view {{
            display: flex;
            align-items: center;
            gap: 8px;
        }}

        .view-btn {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 7px 12px;
            border: 1px solid var(--border-subtle);
            background-color: var(--bg-surface-alt);
            border-radius: var(--radius-sm);
            font-size: 13px;
            font-weight: 600;
            color: var(--text-secondary);
            cursor: pointer;
            transition: all var(--transition-fast);
        }}

        .view-btn.active {{
            background-color: var(--brand-primary);
            color: var(--brand-on-primary);
            border-color: var(--brand-primary);
        }}

        /* CATEGORY FILTER PILLS */
        .category-pills-bar {{
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 6px;
            overflow-x: visible;
            max-width: 100%;
            scrollbar-width: none;
            -ms-overflow-style: none;
        }}

        .category-pills-bar::-webkit-scrollbar {{
            display: none;
        }}

        .filter-pill {{
            border: 1px solid var(--border-subtle);
            background-color: var(--bg-surface-alt);
            color: var(--text-secondary);
            padding: 4px 10px;
            border-radius: var(--radius-full);
            font-size: 12px;
            font-weight: 600;
            cursor: pointer;
            display: inline-flex;
            align-items: center;
            gap: 5px;
            max-width: 100%;
            line-height: 1.25;
            transition: all var(--transition-fast);
        }}

        .filter-pill:hover {{
            background-color: var(--bg-surface-elevated);
            color: var(--text-primary);
        }}

        .filter-pill.active {{
            background-color: var(--brand-primary);
            color: var(--brand-on-primary);
            border-color: var(--brand-primary);
        }}

        .filter-pill .pill-cnt {{
            font-size: 11px;
            opacity: 1;
            color: var(--text-primary);
            background: rgba(15, 23, 42, 0.08);
            padding: 1px 6px;
            border-radius: var(--radius-full);
            flex-shrink: 0;
        }}

        [data-theme="dark"] .filter-pill .pill-cnt {{
            background: rgba(248, 250, 252, 0.14);
        }}

        .filter-pill.active .pill-cnt {{
            color: var(--brand-on-primary);
            background: rgba(255, 255, 255, 0.22);
        }}

        [data-theme="dark"] .filter-pill.active .pill-cnt {{
            background: rgba(11, 17, 32, 0.2);
        }}

        .filter-status-info {{
            font-size: 12px;
            color: var(--text-muted);
            display: flex;
            align-items: center;
            justify-content: space-between;
        }}

        /* CATEGORY SECTIONS */
        .category-section {{
            margin-bottom: 40px;
        }}

        .section-header {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 16px;
            padding-bottom: 12px;
            border-bottom: 2px solid var(--border-subtle);
            margin-bottom: 16px;
            flex-wrap: wrap;
        }}

        .section-title-wrap {{
            display: flex;
            align-items: center;
            gap: 10px;
        }}

        .section-icon {{
            font-size: 24px;
        }}

        .section-title {{
            font-size: 20px;
            font-weight: 800;
            color: var(--text-primary);
            letter-spacing: -0.3px;
        }}

        .section-count-badge {{
            font-size: 13px;
            font-weight: 700;
            background-color: var(--brand-primary-light);
            color: var(--brand-primary);
            padding: 2px 10px;
            border-radius: var(--radius-full);
        }}

        [data-theme="dark"] .section-count-badge {{
            background-color: rgba(56, 189, 248, 0.2);
            color: #7dd3fc;
        }}

        .section-sources-pill {{
            font-size: 13px;
            color: var(--text-muted);
            display: flex;
            align-items: center;
            gap: 8px;
        }}

        .pill-cafef strong {{ color: var(--cafef-text-accessible); }}
        .pill-bdt strong {{ color: var(--baodautu-red); }}
        .pill-divider {{ opacity: 0.4; }}

        .section-overview {{
            background: linear-gradient(to right, var(--bg-surface-alt), var(--bg-surface));
            border-left: 4px solid var(--brand-primary);
            padding: 12px 16px;
            border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
            margin-bottom: 18px;
            font-size: 14px;
            color: var(--text-secondary);
            line-height: 1.5;
        }}

        .overview-bulb {{
            margin-right: 6px;
        }}

        /* NEWS GRID & CARDS */
        .news-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
            gap: 16px;
        }}

        /* LIST VIEW MODE */
        .news-grid.list-view {{
            grid-template-columns: 1fr;
            gap: 10px;
        }}

        .news-card {{
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-md);
            padding: 18px;
            box-shadow: var(--shadow-sm);
            display: flex;
            flex-direction: column;
            justify-content: flex-start;
            position: relative;
            transition: transform var(--transition-fast), box-shadow var(--transition-fast), border-color var(--transition-fast);
        }}

        .news-card:hover {{
            transform: translateY(-2px);
            box-shadow: var(--shadow-md);
            border-color: var(--border-strong);
        }}

        .news-card.is-featured {{
            border-left: 4px solid var(--gold-accent);
        }}

        .card-header {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            margin-bottom: 10px;
        }}

        .card-badges {{
            display: flex;
            align-items: center;
            gap: 6px;
            flex-wrap: wrap;
        }}

        .badge-source {{
            font-size: 11.5px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.3px;
            padding: 2px 8px;
            border-radius: var(--radius-sm);
        }}

        .badge-source.cafef {{
            background-color: var(--cafef-bg);
            color: var(--cafef-text);
        }}

        .badge-source.baodautu {{
            background-color: var(--baodautu-bg);
            color: var(--baodautu-text);
        }}

        .badge-featured {{
            font-size: 11px;
            font-weight: 700;
            background-color: var(--gold-bg);
            color: var(--gold-text);
            padding: 2px 7px;
            border-radius: var(--radius-sm);
        }}

        .badge-time {{
            font-size: 12px;
            color: var(--text-muted);
            display: inline-flex;
            align-items: center;
            gap: 4px;
        }}

        .card-title {{
            font-size: 16px;
            font-weight: 700;
            line-height: 1.4;
            margin-bottom: 10px;
        }}

        .card-title a {{
            color: var(--text-primary);
            text-decoration: none;
            transition: color var(--transition-fast);
        }}

        .card-title a:hover {{
            color: var(--brand-primary);
            text-decoration: underline;
        }}

        .card-summary {{
            font-size: 14px;
            color: var(--text-secondary);
            line-height: 1.6;
            margin-bottom: 14px;
            display: -webkit-box;
            -webkit-line-clamp: 3;
            -webkit-box-orient: vertical;
            overflow: hidden;
        }}

        .news-grid.list-view .card-summary {{
            -webkit-line-clamp: 2;
        }}

        .card-footer {{
            margin-top: auto;
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding-top: 10px;
            border-top: 1px dashed var(--border-subtle);
            font-size: 12px;
            color: var(--text-muted);
        }}

        .card-category-tag {{
            font-size: 12px;
            color: var(--text-muted);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            max-width: 240px;
        }}

        .btn-copy-link {{
            background: none;
            border: 1px solid var(--border-subtle);
            padding: 3px 8px;
            border-radius: var(--radius-sm);
            font-size: 11.5px;
            color: var(--text-secondary);
            cursor: pointer;
            display: inline-flex;
            align-items: center;
            gap: 4px;
            transition: all var(--transition-fast);
        }}

        .btn-copy-link:hover {{
            background-color: var(--bg-surface-elevated);
            color: var(--text-primary);
        }}

        /* SECTION EXPAND BAR */
        .section-expand-bar {{
            margin-top: 16px;
            text-align: center;
        }}

        .btn-expand-section {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 8px 18px;
            background-color: var(--bg-surface-alt);
            border: 1px dashed var(--border-strong);
            border-radius: var(--radius-full);
            color: var(--brand-primary);
            font-size: 13.5px;
            font-weight: 600;
            cursor: pointer;
            transition: all var(--transition-fast);
        }}

        .btn-expand-section:hover {{
            background-color: var(--brand-primary-light);
            border-color: var(--brand-primary);
        }}

        /* TOAST NOTIFICATION */
        .toast {{
            position: fixed;
            bottom: 80px;
            right: 24px;
            background-color: #0f172a;
            color: #ffffff;
            padding: 10px 18px;
            border-radius: var(--radius-md);
            font-size: 13.5px;
            font-weight: 600;
            box-shadow: var(--shadow-lg);
            z-index: 1000;
            display: flex;
            align-items: center;
            gap: 8px;
            opacity: 0;
            transform: translateY(20px);
            transition: all var(--transition-normal);
            pointer-events: none;
        }}

        .toast.show {{
            opacity: 1;
            transform: translateY(0);
        }}

        /* FLOATING BACK TO TOP */
        .back-to-top {{
            position: fixed;
            bottom: 24px;
            left: auto;
            right: 24px;
            width: 44px;
            height: 44px;
            border-radius: 50%;
            background-color: var(--brand-primary);
            color: var(--brand-on-primary);
            border: none;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            box-shadow: var(--shadow-md);
            opacity: 0;
            transform: scale(0.8);
            transition: all var(--transition-normal);
            pointer-events: none;
            z-index: 99;
        }}

        .back-to-top.show {{
            opacity: 1;
            transform: scale(1);
            pointer-events: auto;
        }}

        .back-to-top:hover {{
            background-color: var(--brand-primary-hover);
        }}

        /* FOOTER */
        .app-footer {{
            margin-top: 60px;
            padding-top: 24px;
            border-top: 1px solid var(--border-subtle);
            text-align: center;
            font-size: 13.5px;
            color: var(--text-muted);
        }}

        .app-footer a {{
            color: var(--brand-primary);
            text-decoration: none;
            font-weight: 600;
        }}

        /* PRINT STYLES */
        @media print {{
            body {{
                background-color: #ffffff !important;
                color: #000000 !important;
            }}
            .toolbar-sticky, .header-actions, .btn-copy-link, .back-to-top, .toast, .section-expand-bar {{
                display: none !important;
            }}
            .app-container {{
                padding: 0 !important;
                max-width: 100% !important;
            }}
            .app-header {{
                background: #f1f5f9 !important;
                color: #0f172a !important;
                border: 1px solid #cbd5e1 !important;
                box-shadow: none !important;
            }}
            .news-card {{
                box-shadow: none !important;
                border: 1px solid #e2e8f0 !important;
                break-inside: avoid;
            }}
        }}

        /* AI EXECUTIVE SUMMARY CARD */
        .ai-summary-card {{
            background: linear-gradient(135deg, rgba(15, 76, 129, 0.05) 0%, rgba(2, 132, 199, 0.06) 100%);
            background-color: var(--bg-surface);
            border: 1px solid var(--border-strong);
            border-left: 5px solid var(--brand-primary);
            border-radius: var(--radius-md);
            padding: 22px 24px;
            margin-bottom: 24px;
            box-shadow: var(--shadow-md);
        }}

        [data-theme="dark"] .ai-summary-card {{
            background: linear-gradient(135deg, rgba(56, 189, 248, 0.08) 0%, rgba(30, 41, 59, 0.95) 100%);
        }}

        .ai-card-header {{
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 12px;
            flex-wrap: wrap;
            margin-bottom: 16px;
        }}

        .ai-title-wrap {{
            display: flex;
            align-items: center;
            gap: 12px;
        }}

        .ai-sparkle {{
            font-size: 26px;
            background: var(--brand-primary-light);
            padding: 6px 10px;
            border-radius: var(--radius-md);
            line-height: 1;
        }}

        .ai-card-title {{
            font-size: 18px;
            font-weight: 800;
            color: var(--brand-primary);
            letter-spacing: 0.2px;
            margin-bottom: 4px;
        }}

        .ai-badges-row {{
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
        }}

        .ai-badge {{
            display: inline-flex;
            align-items: center;
            font-size: 12px;
            font-weight: 600;
            padding: 2px 10px;
            border-radius: var(--radius-full);
        }}

        .ai-badge-model {{
            background-color: var(--brand-primary-light);
            color: var(--brand-primary);
        }}

        [data-theme="dark"] .ai-badge-model {{
            background-color: rgba(56, 189, 248, 0.18);
            color: #7dd3fc;
        }}

        .ai-badge-clean {{
            background-color: var(--gold-bg);
            color: var(--gold-text);
        }}

        .ai-collapse-btn {{
            background-color: var(--bg-surface-elevated);
            color: var(--text-secondary);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-full);
            padding: 6px 14px;
            font-size: 12.5px;
            font-weight: 600;
            cursor: pointer;
            transition: all var(--transition-fast);
        }}

        .ai-collapse-btn:hover {{
            border-color: var(--brand-primary);
            color: var(--brand-primary);
        }}

        .ai-card-body.collapsed {{
            display: none;
        }}

        .ai-exec-box {{
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-sm);
            padding: 14px 16px;
            margin-bottom: 16px;
            font-size: 15px;
            line-height: 1.65;
            color: var(--text-primary);
        }}

        .ai-block {{
            margin-top: 16px;
        }}

        .ai-subtitle {{
            font-size: 15px;
            font-weight: 700;
            color: var(--text-primary);
            margin-bottom: 10px;
        }}

        .ai-takeaways-list {{
            margin: 0;
            padding-left: 20px;
            display: flex;
            flex-direction: column;
            gap: 6px;
            color: var(--text-secondary);
        }}

        .ai-takeaways-list li {{
            line-height: 1.55;
        }}

        .ai-stories-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
            gap: 10px;
        }}

        .ai-story-item {{
            display: flex;
            gap: 10px;
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-sm);
            padding: 12px 14px;
            transition: border-color var(--transition-fast), transform var(--transition-fast);
        }}

        .ai-story-item:hover {{
            border-color: var(--brand-primary);
            transform: translateY(-1px);
        }}

        .ai-story-rank {{
            flex-shrink: 0;
            width: 24px;
            height: 24px;
            border-radius: 50%;
            background-color: var(--brand-primary);
            color: #ffffff;
            font-size: 12px;
            font-weight: 700;
            display: flex;
            align-items: center;
            justify-content: center;
            margin-top: 2px;
        }}

        .ai-story-body {{
            min-width: 0;
            flex: 1;
        }}

        .ai-story-meta {{
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 6px;
            margin-bottom: 4px;
            font-size: 12px;
            color: var(--text-muted);
        }}

        .ai-story-cat {{
            font-weight: 600;
            color: var(--text-secondary);
        }}

        .ai-story-link {{
            display: block;
            color: var(--text-primary);
            text-decoration: none;
            font-weight: 700;
            line-height: 1.4;
            margin-bottom: 4px;
        }}

        .ai-story-link:hover {{
            color: var(--brand-primary);
            text-decoration: underline;
        }}

        .ai-story-reason {{
            font-size: 13.5px;
            color: var(--text-secondary);
            line-height: 1.45;
            margin: 0;
        }}

        .ai-sectors-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
            gap: 10px;
        }}

        .ai-sector-card {{
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-sm);
            padding: 10px 14px;
            cursor: pointer;
            transition: border-color var(--transition-fast), box-shadow var(--transition-fast);
        }}

        .ai-sector-card:hover {{
            border-color: var(--brand-primary);
            box-shadow: var(--shadow-sm);
        }}

        .ai-sector-title {{
            font-size: 13.5px;
            font-weight: 700;
            color: var(--brand-primary);
            margin-bottom: 4px;
        }}

        .ai-sector-text {{
            font-size: 13.5px;
            color: var(--text-secondary);
            line-height: 1.5;
            margin: 0;
        }}

        /* SENTIMENT, HOT TOPICS, OPP/RISK & FOCUS DEEP-DIVE CARDS */
        .sentiment-positive {{
            background-color: #dcfce7;
            color: #166534;
        }}
        .sentiment-neutral {{
            background-color: #e0f2fe;
            color: #075985;
        }}
        .sentiment-cautious {{
            background-color: #fef3c7;
            color: #92400e;
        }}
        [data-theme="dark"] .sentiment-positive {{
            background-color: rgba(34, 197, 94, 0.2);
            color: #86efac;
        }}
        [data-theme="dark"] .sentiment-neutral {{
            background-color: rgba(56, 189, 248, 0.2);
            color: #7dd3fc;
        }}
        [data-theme="dark"] .sentiment-cautious {{
            background-color: rgba(251, 191, 36, 0.2);
            color: #fde68a;
        }}

        .ai-sentiment-reason {{
            margin-top: 8px;
            padding-top: 8px;
            border-top: 1px dashed var(--border-subtle);
            font-size: 13.5px;
            color: var(--text-secondary);
        }}

        .ai-topics-row {{
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 6px;
            margin-bottom: 14px;
        }}

        .ai-topics-label {{
            font-size: 12.5px;
            font-weight: 700;
            color: var(--text-secondary);
            margin-right: 2px;
        }}

        .ai-topic-chip {{
            border: 1px solid var(--border-strong);
            background-color: var(--bg-surface);
            color: var(--brand-primary);
            padding: 3px 10px;
            border-radius: var(--radius-full);
            font-size: 12px;
            font-weight: 600;
            cursor: pointer;
            transition: all var(--transition-fast);
        }}

        .ai-topic-chip:hover {{
            background-color: var(--brand-primary);
            color: var(--brand-on-primary);
            border-color: var(--brand-primary);
        }}

        .ai-opp-risk-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
            gap: 12px;
            margin-bottom: 18px;
        }}

        .ai-signal-box {{
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-sm);
            padding: 12px 15px;
        }}

        .ai-signal-opp {{
            border-left: 4px solid #16a34a;
        }}

        .ai-signal-risk {{
            border-left: 4px solid #dc2626;
        }}

        .ai-signal-title {{
            font-size: 13.5px;
            font-weight: 700;
            color: var(--text-primary);
            margin-bottom: 6px;
        }}

        .ai-signal-list {{
            margin: 0;
            padding-left: 18px;
            font-size: 13.5px;
            color: var(--text-secondary);
            display: flex;
            flex-direction: column;
            gap: 4px;
            line-height: 1.5;
        }}

        .ai-focus-grid {{
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 14px;
        }}

        @media (max-width: 900px) {{
            .ai-focus-grid {{
                grid-template-columns: 1fr;
            }}
        }}

        .ai-focus-card {{
            background-color: var(--bg-surface);
            border: 1px solid var(--border-strong);
            border-top: 4px solid var(--brand-primary);
            border-radius: var(--radius-md);
            padding: 16px 18px;
            display: flex;
            flex-direction: column;
            gap: 10px;
            box-shadow: var(--shadow-sm);
        }}

        .ai-focus-banking {{ border-top-color: #0284c7; }}
        .ai-focus-public_investment {{ border-top-color: #d97706; }}
        .ai-focus-fdi {{ border-top-color: #059669; }}
        .ai-focus-real_estate {{ border-top-color: #7c3aed; }}

        .ai-focus-head {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
        }}

        .ai-focus-title-btn {{
            background: none;
            border: none;
            padding: 0;
            font-family: inherit;
            font-size: 15.5px;
            font-weight: 800;
            color: var(--brand-primary);
            cursor: pointer;
            display: inline-flex;
            align-items: center;
            gap: 6px;
            text-align: left;
        }}

        .ai-focus-title-btn:hover {{
            text-decoration: underline;
        }}

        .ai-focus-count {{
            font-size: 11.5px;
            font-weight: 700;
            padding: 2px 8px;
            border-radius: var(--radius-full);
            background-color: var(--bg-surface-elevated);
            color: var(--text-secondary);
            white-space: nowrap;
        }}

        .ai-focus-overview {{
            font-size: 14px;
            line-height: 1.6;
            color: var(--text-primary);
            margin: 0;
        }}

        .ai-focus-sub {{
            background-color: var(--bg-surface-alt);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-sm);
            padding: 9px 12px;
        }}

        .ai-focus-label {{
            font-size: 12.5px;
            font-weight: 700;
            color: var(--text-primary);
            margin-bottom: 5px;
        }}

        .ai-focus-metrics {{
            margin: 0;
            padding-left: 18px;
            font-size: 13px;
            color: var(--text-secondary);
            display: flex;
            flex-direction: column;
            gap: 3px;
            line-height: 1.45;
        }}

        .ai-focus-trend {{
            font-size: 13.5px;
            line-height: 1.5;
            color: var(--text-secondary);
        }}

        .ai-focus-watch {{
            font-size: 13px;
            line-height: 1.45;
            background-color: var(--gold-bg);
            color: var(--gold-text);
            padding: 8px 10px;
            border-radius: var(--radius-sm);
        }}

        .ai-focus-links {{
            margin: 0;
            padding: 0;
            list-style: none;
            display: flex;
            flex-direction: column;
            gap: 6px;
            font-size: 13px;
        }}

        .ai-focus-links li {{
            line-height: 1.4;
        }}

        .ai-focus-links a {{
            color: var(--text-primary);
            text-decoration: none;
            font-weight: 600;
        }}

        .ai-focus-links a:hover {{
            color: var(--brand-primary);
            text-decoration: underline;
        }}

        .ai-impact-badge {{
            font-size: 11px;
            font-weight: 700;
            padding: 2px 7px;
            border-radius: var(--radius-full);
        }}

        .impact-positive {{
            background-color: #dcfce7;
            color: #166534;
        }}
        .impact-negative {{
            background-color: #fee2e2;
            color: #991b1b;
        }}
        .impact-neutral {{
            background-color: var(--bg-surface-elevated);
            color: var(--text-secondary);
        }}
        [data-theme="dark"] .impact-positive {{
            background-color: rgba(34, 197, 94, 0.2);
            color: #86efac;
        }}
        [data-theme="dark"] .impact-negative {{
            background-color: rgba(248, 113, 113, 0.2);
            color: #fca5a5;
        }}

        .ai-affected-tag {{
            font-size: 11.5px;
            font-weight: 600;
            color: var(--text-secondary);
        }}

        .ai-metric-hl {{
            color: var(--brand-primary);
            font-weight: 700;
        }}

        .ai-trend-history {{
            margin-top: 10px;
            padding-top: 10px;
            border-top: 1px dashed var(--border-subtle);
            font-size: 13.5px;
            color: var(--text-secondary);
        }}

        .ai-trend-history-title {{
            font-weight: 700;
            color: var(--brand-primary);
            margin-bottom: 4px;
        }}

        .ai-trend-history-list {{
            margin: 0;
            padding-left: 18px;
            display: flex;
            flex-direction: column;
            gap: 3px;
            line-height: 1.5;
        }}

        .ai-score-badge {{
            display: inline-block;
            font-size: 11px;
            font-weight: 800;
            padding: 1px 6px;
            border-radius: var(--radius-sm);
            vertical-align: middle;
        }}

        .ai-score-badge.score-high {{
            background-color: #dcfce7;
            color: #166534;
        }}

        .ai-score-badge.score-mid {{
            background-color: #e0f2fe;
            color: #0369a1;
        }}

        [data-theme="dark"] .ai-score-badge.score-high {{
            background-color: rgba(34, 197, 94, 0.2);
            color: #86efac;
        }}

        [data-theme="dark"] .ai-score-badge.score-mid {{
            background-color: rgba(56, 189, 248, 0.2);
            color: #7dd3fc;
        }}

        /* STATUS BANNERS (A3: Dữ liệu chưa đủ 24h / AI lỗi) */
        .status-banner {{
            border-radius: var(--radius-md);
            padding: 11px 16px;
            margin-bottom: 16px;
            font-size: 14px;
            line-height: 1.5;
        }}

        .status-banner.banner-warn {{
            background-color: var(--gold-bg);
            color: var(--gold-text);
            border: 1px solid var(--gold-accent);
        }}

        .status-banner.banner-error {{
            background-color: var(--baodautu-bg);
            color: var(--baodautu-text);
            border: 1px solid var(--baodautu-red);
        }}

        /* COMPACT OTHER SECTORS DIGEST & AI DISCLAIMER */
        .ai-focus-section-head {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            margin-bottom: 10px;
            flex-wrap: wrap;
        }}

        .ai-focus-mobile-toggle {{
            display: none;
            background-color: var(--bg-surface-elevated);
            color: var(--text-primary);
            border: 1px solid var(--border-strong);
            border-radius: var(--radius-full);
            padding: 5px 12px;
            font-size: 12.5px;
            font-weight: 600;
            cursor: pointer;
        }}

        .ai-other-sectors-box {{
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-sm);
            padding: 12px 15px;
        }}

        .ai-other-sectors-list {{
            margin: 0;
            padding-left: 18px;
            display: flex;
            flex-direction: column;
            gap: 6px;
            font-size: 13.5px;
            color: var(--text-secondary);
            line-height: 1.5;
        }}

        .ai-other-cat-btn {{
            background: none;
            border: none;
            padding: 0;
            font-family: inherit;
            font-size: inherit;
            font-weight: 700;
            color: var(--brand-primary);
            cursor: pointer;
        }}

        .ai-other-cat-btn:hover {{
            text-decoration: underline;
        }}

        .ai-disclaimer {{
            margin-top: 14px;
            padding-top: 10px;
            border-top: 1px dashed var(--border-subtle);
            font-size: 12.5px;
            color: var(--text-muted);
        }}

        .topic-cnt {{
            font-size: 10.5px;
            opacity: 0.85;
            margin-left: 2px;
        }}

        /* PART 2: COLLAPSIBLE RAW NEWS ARCHIVE BAR */
        .raw-news-section {{
            margin-top: 8px;
        }}

        .raw-news-bar {{
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-md);
            padding: 12px 16px;
            box-shadow: var(--shadow-sm);
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            flex-wrap: wrap;
        }}

        .raw-news-toggle-btn {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 8px 16px;
            border-radius: var(--radius-full);
            border: 1px solid var(--brand-primary);
            background-color: var(--brand-primary);
            color: var(--brand-on-primary);
            font-family: inherit;
            font-size: 13.5px;
            font-weight: 700;
            cursor: pointer;
            white-space: nowrap;
            transition: opacity var(--transition-fast);
        }}

        .raw-news-toggle-btn:hover {{
            opacity: 0.92;
        }}

        .raw-news-drawer {{
            margin-top: 14px;
        }}

        .raw-filters-panel {{
            background-color: var(--bg-surface);
            border: 1px solid var(--border-subtle);
            border-radius: var(--radius-md);
            padding: 12px 14px;
            margin-bottom: 16px;
            display: flex;
            flex-direction: column;
            gap: 10px;
        }}

        .raw-filters-top {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            flex-wrap: wrap;
        }}

        .active-topic-pill {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background-color: var(--brand-primary-light);
            color: var(--brand-primary);
            border-radius: var(--radius-full);
            padding: 3px 10px;
            font-size: 12.5px;
            font-weight: 700;
        }}

        [data-theme="dark"] .active-topic-pill {{
            background-color: rgba(56, 189, 248, 0.2);
            color: #7dd3fc;
        }}

        .active-topic-clear {{
            background: none;
            border: none;
            color: inherit;
            font-weight: 800;
            cursor: pointer;
            padding: 0 2px;
        }}

        @media print {{
            .ai-collapse-btn, .ai-topics-row, .history-nav, .archive-banner, .ai-focus-mobile-toggle, .raw-news-bar, .raw-filters-panel {{
                display: none !important;
            }}
            .ai-card-body.collapsed, .ai-focus-grid.mobile-collapsed {{
                display: block !important;
            }}
        }}

        @media (max-width: 768px) {{
            .history-select {{
                max-width: 190px;
            }}
            .ai-focus-mobile-toggle {{
                display: inline-flex;
                align-items: center;
            }}
            .ai-focus-grid.mobile-collapsed {{
                display: none;
            }}
        }}

        @media (max-width: 640px) {{
            .app-container {{
                padding: 16px 12px 40px;
            }}
            .app-header {{
                padding: 20px 18px;
            }}
            .header-title-box h1 {{
                font-size: 21px;
            }}
            .news-grid, .ai-stories-grid, .ai-sectors-grid, .ai-focus-grid, .ai-opp-risk-grid {{
                grid-template-columns: 1fr;
            }}
            .raw-news-toggle-btn {{
                width: 100%;
                justify-content: center;
            }}
            .back-to-top {{
                width: 36px;
                height: 36px;
                right: 12px;
                bottom: 14px;
            }}
            .back-to-top.show {{
                opacity: 0.85;
            }}
        }}
    </style>
</head>
<body class="{body_font_class}">
    <div class="app-container">
        <!-- HEADER -->
        <header class="app-header">
            <div class="header-top">
                <div class="brand-block">
                    <span class="brand-logo-icon">📰</span>
                    <div class="header-title-box">
                        <h1>BẢN TIN KINH TẾ & ĐẦU TƯ 24H</h1>
                        <p>Dashboard Báo cáo Hợp nhất Đa nguồn từ CafeF & Báo Đầu Tư</p>
                    </div>
                </div>
                <div class="header-actions">
                    <div class="history-nav" id="historyNav" style="display: none;">
                        <button type="button" class="history-step-btn" id="historyPrevBtn" aria-label="Bản tin ngày trước đó" title="Bản tin ngày trước đó" onclick="stepHistory(1)">◀</button>
                        <select id="historySelect" class="history-select" aria-label="Chọn ngày bản tin lưu trữ" title="Chọn ngày bản tin lưu trữ" onchange="onHistorySelectChange(this.value)"></select>
                        <button type="button" class="history-step-btn" id="historyNextBtn" aria-label="Bản tin ngày sau đó" title="Bản tin ngày sau đó" onclick="stepHistory(-1)">▶</button>
                    </div>
                    <button class="header-btn" onclick="toggleFont()" id="fontToggleBtn" title="Chuyển đổi Font chữ Times New Roman / Sans-serif">
                        <span id="fontIcon">🔤</span> <span id="fontText">Font: Times New Roman</span>
                    </button>
                    <button class="header-btn" onclick="toggleTheme()" id="themeBtn" title="Chuyển chế độ Sáng / Tối">
                        <span id="themeIcon">🌙</span> <span id="themeText">Chế độ tối</span>
                    </button>
                    <button class="header-btn" onclick="window.print()" title="In hoặc lưu dạng PDF">
                        🖨️ In / PDF
                    </button>
                    <button class="header-btn" onclick="exportDataJSON()" title="Tải toàn bộ dữ liệu JSON">
                        📥 Tải JSON
                    </button>
                </div>
            </div>

            <div class="header-meta-bar">
                <div class="meta-pill">
                    <span>🕒 Cập nhật:</span>
                    <strong>{datetime_display}</strong>
                </div>
                <div class="meta-pill">
                    <span>⏱️ Khung giờ:</span>
                    <strong>24 giờ qua</strong>
                </div>
                <div class="meta-pill">
                    <span>📊 Tổng cộng:</span>
                    <strong>{total_articles} bài viết</strong>
                </div>
                <div class="meta-pill">
                    <span>🔗 Nguồn:</span>
                    <strong>CafeF ({cafef_count})</strong> & <strong>Báo Đầu Tư ({baodautu_count})</strong>
                </div>
            </div>
        </header>

        <!-- ARCHIVE BANNER (chỉ hiện khi xem lại bản tin ngày cũ) -->
        <div class="archive-banner" id="archiveBanner" style="display: none;" role="status">
            <span id="archiveBannerText">📂 Đang xem bản tin lưu trữ ngày {date_display}</span>
            <a class="archive-latest-link" id="archiveLatestLink" href="../index.html">↩ Về bản tin mới nhất</a>
        </div>

        {status_banners_html}

        <!-- KPI METRICS (4 THẺ GỌN) -->
        <section class="metrics-grid">
            <div class="metric-card">
                <div class="metric-header">
                    <span class="metric-label">Tổng bài viết 24h</span>
                    <span class="metric-icon">📑</span>
                </div>
                <div class="metric-value">{total_articles}</div>
                <div class="metric-footer">Hợp nhất từ CafeF &amp; Báo Đầu Tư</div>
            </div>
            <div class="metric-card">
                <div class="metric-header">
                    <span class="metric-label">Nguồn CafeF</span>
                    <span class="metric-icon">🔵</span>
                </div>
                <div class="metric-value" style="color: var(--cafef-text-accessible);">{cafef_count}</div>
                <div class="metric-footer">{(cafef_count/total_articles*100) if total_articles else 0:.1f}% tổng số tin tức</div>
            </div>
            <div class="metric-card">
                <div class="metric-header">
                    <span class="metric-label">Nguồn Báo Đầu Tư</span>
                    <span class="metric-icon">🔴</span>
                </div>
                <div class="metric-value" style="color: var(--baodautu-red);">{baodautu_count}</div>
                <div class="metric-footer">{(baodautu_count/total_articles*100) if total_articles else 0:.1f}% tổng số tin tức</div>
            </div>
            {kpi4_html}
        </section>

        <!-- PHẦN 1: BẢN TIN NHẬN ĐỊNH TỔNG HỢP (1 KHỐI DUY NHẤT) -->
        {ai_summary_html}

        <!-- PHẦN 2: KHO TIN GỐC 24H (1 DANH SÁCH PHẲNG DUY NHẤT, THU GỌN MẶC ĐỊNH) -->
        <main id="mainContent" class="raw-news-section">
            <div class="raw-news-bar">
                <div class="search-box-wrap">
                    <svg class="search-icon" aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>
                    <input type="text" id="searchInput" class="search-input" aria-label="Tìm kiếm trong kho tin gốc 24h" placeholder="Tìm nhanh trong {total_articles} bài gốc (lãi suất, fdi, cao tốc, mã cổ phiếu...)" oninput="handleSearch(this.value)">
                    <button type="button" class="search-clear-btn" id="searchClearBtn" aria-label="Xóa từ khóa tìm kiếm" onclick="clearSearch()" title="Xóa tìm kiếm">✕</button>
                </div>
                <button type="button" class="raw-news-toggle-btn" id="rawNewsToggleBtn" aria-expanded="{'true' if raw_news_default_open else 'false'}" onclick="toggleRawNewsDrawer()">
                    {'▲ Thu gọn kho tin gốc' if raw_news_default_open else f'📂 Mở kho tin gốc ({total_articles} bài)'}
                </button>
            </div>

            <div class="raw-news-drawer" id="rawNewsDrawer" style="display: {'block' if raw_news_default_open else 'none'};">
                <div class="raw-filters-panel">
                    <div class="raw-filters-top">
                        <div class="filter-group-source" role="group" aria-label="Lọc theo nguồn báo">
                            <button type="button" class="source-btn active" data-source="all" onclick="setSourceFilter('all', this)">Tất cả</button>
                            <button type="button" class="source-btn cafef-btn" data-source="CafeF" onclick="setSourceFilter('CafeF', this)">🔵 CafeF</button>
                            <button type="button" class="source-btn bdt-btn" data-source="Báo Đầu Tư" onclick="setSourceFilter('Báo Đầu Tư', this)">🔴 Báo Đầu Tư</button>
                        </div>

                        <div class="filter-group-view">
                            <span class="active-topic-pill" id="activeTopicBadge" style="display: none;">
                                <span id="activeTopicLabel"></span>
                                <button type="button" class="active-topic-clear" aria-label="Bỏ lọc chủ đề nóng" onclick="clearTopicFilter()">✕</button>
                            </span>
                            <button type="button" class="view-btn" id="btnViewMode" onclick="toggleViewLayout(this)" title="Chuyển dạng Thẻ / Danh sách">
                                🗂️ Thẻ
                            </button>
                        </div>
                    </div>

                    <nav class="category-pills-bar" aria-label="Lọc theo chuyên mục">
                        {cat_filter_pills}
                    </nav>

                    <div class="filter-status-info">
                        <span id="filterStats">Đang hiển thị <strong>{non_other_total if non_other_total > 0 else total_articles}</strong> / {total_articles} bài viết ({'xếp theo điểm AI' if has_ai_scores else 'mới nhất trước'})</span>
                    </div>
                </div>

                <div class="news-grid" id="flatNewsGrid">
                    {flat_cards_html}
                </div>

                <div id="emptyState" style="display: none; text-align: center; padding: 48px 20px; color: var(--text-muted);">
                    <p style="font-size: 16px; font-weight: 600; margin-bottom: 12px;">Không tìm thấy bài viết phù hợp với bộ lọc hiện tại.</p>
                    <button type="button" class="view-btn active" onclick="resetAllFilters()">Đặt lại bộ lọc</button>
                </div>
            </div>
        </main>

        <!-- FOOTER -->
        <footer class="app-footer">
            <p>Báo cáo Dashboard Kinh tế & Đầu tư 24h được tạo tự động bởi <strong>Antigravity AI Assistant</strong></p>
            <p style="margin-top: 6px;">Nguồn thông tin chính thức: <a href="https://cafef.vn" target="_blank" rel="noopener">CafeF.vn</a> & <a href="https://baodautu.vn" target="_blank" rel="noopener">baodautu.vn</a></p>
            <p style="margin-top: 8px; font-size: 12px; color: var(--text-muted);">Phiên bản Dashboard Tương tác • Hỗ trợ mở ngoại tuyến trên mọi trình duyệt Web</p>
        </footer>
    </div>

    <!-- FLOATING BACK TO TOP -->
    <button type="button" class="back-to-top" id="backToTopBtn" aria-label="Lên đầu trang" onclick="scrollToTop()" title="Lên đầu trang">
        <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="18 15 12 9 6 15"></polyline></svg>
    </button>

    <!-- TOAST NOTIFICATION -->
    <div class="toast" id="toastBox">
        <span id="toastIcon">📋</span>
        <span id="toastMsg">Đã sao chép liên kết bài viết</span>
    </div>

    <!-- EMBEDDED DATA FOR JSON EXPORT -->
    <script id="rawArticleData" type="application/json">
        {json.dumps([{
            'source': a.get('source'),
            'title': a.get('title'),
            'std_category': a.get('std_category'),
            'original_category': a.get('category'),
            'summary': a.get('summary'),
            'url': a.get('url'),
            'pub_date': a.get('pub_date').isoformat() if isinstance(a.get('pub_date'), datetime) else str(a.get('pub_date'))
        } for a in articles], ensure_ascii=False)}
    </script>

    <!-- JAVASCRIPT LOGIC -->
    <script>
        let currentSearch = "";
        let currentSource = "all";
        let currentCategory = "all";
        let activeTopicIds = null;
        let activeTopicName = "";
        let isListView = false;
        let isRawNewsOpen = {'true' if raw_news_default_open else 'false'};
        const TOTAL_ARTICLES = {total_articles};
        let searchTimer = null;
        let toastTimer = null;

        // Theme Toggle
        function toggleTheme() {{
            const htmlEl = document.documentElement;
            const currentTheme = htmlEl.getAttribute('data-theme') || 'light';
            const newTheme = currentTheme === 'light' ? 'dark' : 'light';
            htmlEl.setAttribute('data-theme', newTheme);
            localStorage.setItem('dashboard_theme', newTheme);
            updateThemeButton(newTheme);
        }}

        function updateThemeButton(theme) {{
            const icon = document.getElementById('themeIcon');
            const text = document.getElementById('themeText');
            if (theme === 'dark') {{
                icon.textContent = '☀️';
                text.textContent = 'Chế độ sáng';
            }} else {{
                icon.textContent = '🌙';
                text.textContent = 'Chế độ tối';
            }}
        }}

        // Font Toggle (Times New Roman / Sans-serif)
        function toggleFont() {{
            const body = document.body;
            const isTimes = body.classList.contains('font-times');
            if (isTimes) {{
                body.classList.remove('font-times');
                body.classList.add('font-sans');
                localStorage.setItem('dashboard_font', 'sans');
                updateFontButton('sans');
            }} else {{
                body.classList.remove('font-sans');
                body.classList.add('font-times');
                localStorage.setItem('dashboard_font', 'times');
                updateFontButton('times');
            }}
        }}

        function updateFontButton(font) {{
            const text = document.getElementById('fontText');
            if (font === 'times') {{
                text.textContent = 'Font: Times New Roman';
            }} else {{
                text.textContent = 'Font: Hiện đại';
            }}
        }}

        // Khởi tạo Preferences
        (function initPreferences() {{
            const savedTheme = localStorage.getItem('dashboard_theme');
            if (savedTheme) {{
                document.documentElement.setAttribute('data-theme', savedTheme);
                updateThemeButton(savedTheme);
            }}
            const savedFont = localStorage.getItem('dashboard_font');
            if (savedFont) {{
                document.body.classList.remove('font-sans', 'font-times');
                document.body.classList.add('font-' + savedFont);
                updateFontButton(savedFont);
            }}
        }})();

        // Phần 2: Mở / Thu gọn Kho tin gốc 24h
        function setRawNewsOpen(open) {{
            isRawNewsOpen = Boolean(open);
            const drawer = document.getElementById('rawNewsDrawer');
            const btn = document.getElementById('rawNewsToggleBtn');
            if (drawer) drawer.style.display = isRawNewsOpen ? 'block' : 'none';
            if (btn) {{
                btn.setAttribute('aria-expanded', isRawNewsOpen ? 'true' : 'false');
                btn.textContent = isRawNewsOpen
                    ? '▲ Thu gọn kho tin gốc'
                    : `📂 Mở kho tin gốc (${{TOTAL_ARTICLES}} bài)`;
            }}
        }}

        function toggleRawNewsDrawer() {{
            setRawNewsOpen(!isRawNewsOpen);
        }}

        // Search Input Handling (Debounce 150ms, tự bung Kho tin gốc khi gõ)
        function handleSearch(val) {{
            const clearBtn = document.getElementById('searchClearBtn');
            const trimmed = (val || "").trim().toLowerCase();
            if (clearBtn) {{
                clearBtn.classList.toggle('active', trimmed.length > 0);
            }}
            clearTimeout(searchTimer);
            searchTimer = setTimeout(() => {{
                currentSearch = trimmed;
                if (currentSearch) {{
                    activeTopicIds = null;
                    activeTopicName = "";
                    syncTopicBadge();
                    setRawNewsOpen(true);
                }}
                applyFilters();
            }}, 150);
        }}

        function clearSearch() {{
            clearTimeout(searchTimer);
            const input = document.getElementById('searchInput');
            if (input) input.value = "";
            currentSearch = "";
            const clearBtn = document.getElementById('searchClearBtn');
            if (clearBtn) clearBtn.classList.remove('active');
            applyFilters();
        }}

        // Source Filter
        function setSourceFilter(src, btn) {{
            currentSource = src;
            document.querySelectorAll('.source-btn').forEach(b => b.classList.remove('active'));
            if (btn) btn.classList.add('active');
            applyFilters();
        }}

        // Category Pills Filter
        document.querySelectorAll('.filter-pill').forEach(pill => {{
            pill.addEventListener('click', () => {{
                activeTopicIds = null;
                activeTopicName = "";
                syncTopicBadge();
                document.querySelectorAll('.filter-pill').forEach(p => p.classList.remove('active'));
                pill.classList.add('active');
                currentCategory = pill.getAttribute('data-cat') || 'all';
                applyFilters();
            }});
        }});

        function syncTopicBadge() {{
            const badge = document.getElementById('activeTopicBadge');
            const label = document.getElementById('activeTopicLabel');
            if (!badge || !label) return;
            if (activeTopicIds && activeTopicName) {{
                label.textContent = `🏷️ #${{activeTopicName}}`;
                badge.style.display = 'inline-flex';
            }} else {{
                badge.style.display = 'none';
            }}
        }}

        function clearTopicFilter() {{
            activeTopicIds = null;
            activeTopicName = "";
            syncTopicBadge();
            applyFilters();
        }}

        // Đặt lại bộ lọc cho Empty State
        function resetAllFilters() {{
            clearTimeout(searchTimer);
            currentSearch = "";
            currentSource = "all";
            currentCategory = "all";
            activeTopicIds = null;
            activeTopicName = "";
            syncTopicBadge();

            const input = document.getElementById('searchInput');
            if (input) input.value = "";
            const clearBtn = document.getElementById('searchClearBtn');
            if (clearBtn) clearBtn.classList.remove('active');
            document.querySelectorAll('.source-btn').forEach((b, i) => b.classList.toggle('active', i === 0));
            document.querySelectorAll('.filter-pill').forEach((p, i) => p.classList.toggle('active', i === 0));
            applyFilters();
        }}

        // Toggle View Mode (Grid vs List)
        function toggleViewLayout(btn) {{
            isListView = !isListView;
            document.querySelectorAll('.news-grid').forEach(g => {{
                if (isListView) {{
                    g.classList.add('list-view');
                }} else {{
                    g.classList.remove('list-view');
                }}
            }});
            if (isListView) {{
                btn.textContent = '📑 Danh sách';
                btn.classList.add('active');
            }} else {{
                btn.textContent = '🗂️ Thẻ';
                btn.classList.remove('active');
            }}
        }}

        // Unified Filter Engine (Flat Raw News Grid)
        function applyFilters() {{
            const cards = document.querySelectorAll('#flatNewsGrid .news-card');
            let visibleCount = 0;

            cards.forEach(card => {{
                const artId = card.getAttribute('data-article-id') || '';
                const src = card.getAttribute('data-source') || '';
                const cat = card.getAttribute('data-category') || '';
                const isOther = card.getAttribute('data-is-other') === 'true';
                const title = card.getAttribute('data-title') || '';
                const summary = card.getAttribute('data-summary') || '';

                const matchSrc = (currentSource === 'all' || src === currentSource);
                const matchSearch = (!currentSearch || title.includes(currentSearch) || summary.includes(currentSearch));

                let matchScope = true;
                if (activeTopicIds) {{
                    matchScope = activeTopicIds.has(artId);
                }} else if (currentCategory === 'all') {{
                    // Ẩn mặc định nhóm "Khác" khi xem Tất cả, nhưng vẫn tìm kiếm được
                    matchScope = (!isOther || Boolean(currentSearch));
                }} else {{
                    matchScope = (cat === currentCategory);
                }}

                const isVisible = matchSrc && matchSearch && matchScope;
                if (isVisible) {{
                    card.style.display = '';
                    visibleCount++;
                }} else {{
                    card.style.display = 'none';
                }}
            }});

            const emptyEl = document.getElementById('emptyState');
            if (emptyEl) {{
                emptyEl.style.display = visibleCount === 0 ? 'block' : 'none';
            }}

            const statsEl = document.getElementById('filterStats');
            if (statsEl) {{
                if (activeTopicIds && activeTopicName) {{
                    statsEl.innerHTML = `Chủ đề <strong>#${{activeTopicName}}</strong>: <strong>${{visibleCount}}</strong> bài viết liên quan`;
                }} else if (!currentSearch && currentSource === 'all' && currentCategory === 'all') {{
                    statsEl.innerHTML = `Đang hiển thị <strong>${{visibleCount}}</strong> / ${{TOTAL_ARTICLES}} bài viết ({'xếp theo điểm AI' if has_ai_scores else 'mới nhất trước'})`;
                }} else {{
                    statsEl.innerHTML = `Tìm thấy <strong>${{visibleCount}}</strong> / ${{TOTAL_ARTICLES}} bài viết phù hợp`;
                }}
            }}
        }}

        // Copy Article Link
        function copyArticleLink(btn) {{
            const url = btn.getAttribute('data-url');
            if (!url || url === '#') return;
            navigator.clipboard.writeText(url).then(() => {{
                showToast("Đã sao chép liên kết vào bộ nhớ tạm");
                const span = btn.querySelector('span');
                const originalText = span.textContent;
                span.textContent = "Đã chép!";
                setTimeout(() => {{
                    span.textContent = originalText;
                }}, 1800);
            }}).catch(() => {{
                showToast("Không thể sao chép liên kết");
            }});
        }}

        // Toast Feedback (hủy timer cũ tránh tắt sớm khi bấm liên tiếp)
        function showToast(msg) {{
            const toast = document.getElementById('toastBox');
            document.getElementById('toastMsg').textContent = msg;
            toast.classList.add('show');
            clearTimeout(toastTimer);
            toastTimer = setTimeout(() => {{
                toast.classList.remove('show');
            }}, 2400);
        }}

        // Đồng bộ nút Back-to-Top cả lúc load và lúc cuộn
        function syncBackToTop() {{
            const btn = document.getElementById('backToTopBtn');
            if (btn) btn.classList.toggle('show', window.scrollY > 300);
        }}
        window.addEventListener('scroll', syncBackToTop, {{ passive: true }});

        function scrollToTop() {{
            window.scrollTo({{ top: 0, behavior: 'smooth' }});
        }}

        // Export JSON Data
        function exportDataJSON() {{
            const rawDataEl = document.getElementById('rawArticleData');
            if (!rawDataEl) return;
            const dataStr = "data:text/json;charset=utf-8," + encodeURIComponent(rawDataEl.textContent.trim());
            const downloadAnchor = document.createElement('a');
            downloadAnchor.setAttribute("href", dataStr);
            downloadAnchor.setAttribute("download", "financial_news_digest_{now.strftime('%Y%m%d_%H%M%S')}.json");
            document.body.appendChild(downloadAnchor);
            downloadAnchor.click();
            downloadAnchor.remove();
            showToast("Đã tải xuống file dữ liệu JSON");
        }}

        // AI Summary Collapse, Mobile 3-Focus Toggle, Jump to Category & Topic Chip Filter
        function toggleAiSummary() {{
            const body = document.getElementById('aiSummaryBody');
            const btn = document.getElementById('aiCollapseBtn');
            if (!body || !btn) return;
            const collapsed = body.classList.toggle('collapsed');
            btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
            btn.textContent = collapsed ? 'Mở rộng ▼' : 'Thu gọn ▲';
        }}

        function toggleAiFocusMobile() {{
            const grid = document.getElementById('aiFocusGrid');
            const btn = document.getElementById('aiFocusMobileToggle');
            if (!grid || !btn) return;
            const cnt = btn.getAttribute('data-count') || '4';
            const collapsed = grid.classList.toggle('mobile-collapsed');
            btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
            btn.textContent = collapsed ? `Xem chi tiết ${{cnt}} mảng ▼` : `Thu gọn ${{cnt}} mảng ▲`;
        }}

        function jumpToCategory(catName) {{
            setRawNewsOpen(true);
            activeTopicIds = null;
            activeTopicName = "";
            syncTopicBadge();
            const pills = document.querySelectorAll('.filter-pill');
            let matched = false;
            pills.forEach(p => {{
                if (p.getAttribute('data-cat') === catName) {{
                    p.click();
                    matched = true;
                }}
            }});
            if (matched) {{
                const mainEl = document.getElementById('mainContent');
                if (mainEl) mainEl.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
            }}
        }}

        function filterByTopicChip(btn) {{
            const topic = btn.getAttribute('data-topic') || '';
            const rawIds = (btn.getAttribute('data-ids') || '').trim();
            const idList = rawIds ? rawIds.split(',').map(s => s.trim()).filter(Boolean) : [];

            setRawNewsOpen(true);
            clearTimeout(searchTimer);
            const input = document.getElementById('searchInput');
            if (input) input.value = "";
            currentSearch = "";
            const clearBtn = document.getElementById('searchClearBtn');
            if (clearBtn) clearBtn.classList.remove('active');
            document.querySelectorAll('.filter-pill').forEach((p, i) => p.classList.toggle('active', i === 0));
            currentCategory = "all";

            if (idList.length > 0) {{
                activeTopicIds = new Set(idList);
                activeTopicName = topic;
                syncTopicBadge();
            }} else {{
                activeTopicIds = null;
                activeTopicName = "";
                syncTopicBadge();
                currentSearch = topic.toLowerCase();
                if (input) input.value = topic;
                if (clearBtn) clearBtn.classList.toggle('active', currentSearch.length > 0);
            }}
            applyFilters();
            const mainEl = document.getElementById('mainContent');
            if (mainEl) mainEl.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
            showToast(`Đang hiển thị bài viết chủ đề "#${{topic}}"`);
        }}

        // Daily Archive / History Navigator
        let historyDays = [];
        let historyInArchive = false;

        function getHistoryTargetUrl(targetDate) {{
            if (!targetDate) return '';
            const latestDate = historyDays.length ? historyDays[0].date : '';
            if (targetDate === latestDate) {{
                return historyInArchive ? '../index.html' : './index.html';
            }}
            return historyInArchive ? `./${{targetDate}}.html` : `./archive/${{targetDate}}.html`;
        }}

        function onHistorySelectChange(targetDate) {{
            if (!targetDate) return;
            const currentReportDate = document.documentElement.getAttribute('data-report-date') || '';
            const latestDate = historyDays.length ? historyDays[0].date : '';
            if (targetDate === currentReportDate && (!historyInArchive || targetDate !== latestDate)) {{
                return;
            }}
            const url = getHistoryTargetUrl(targetDate);
            if (url) window.location.href = url;
        }}

        function stepHistory(delta) {{
            const selectEl = document.getElementById('historySelect');
            if (!selectEl || !historyDays.length) return;
            const idx = historyDays.findIndex(d => d.date === selectEl.value);
            if (idx < 0) return;
            const nextIdx = idx + delta;
            if (nextIdx >= 0 && nextIdx < historyDays.length) {{
                const url = getHistoryTargetUrl(historyDays[nextIdx].date);
                if (url) window.location.href = url;
            }}
        }}

        async function initHistoryNav() {{
            if (window.location.protocol === 'file:') return;
            historyInArchive = window.location.pathname.toLowerCase().includes('/archive/');
            const manifestUrl = (historyInArchive ? './manifest.json' : './archive/manifest.json')
                + '?t=' + Math.floor(Date.now() / 60000);
            try {{
                const resp = await fetch(manifestUrl, {{ cache: 'no-cache' }});
                if (!resp.ok) return;
                const data = await resp.json();
                const days = Array.isArray(data && data.days) ? data.days : [];
                if (!days.length) return;
                historyDays = days;

                const navEl = document.getElementById('historyNav');
                const selectEl = document.getElementById('historySelect');
                const prevBtn = document.getElementById('historyPrevBtn');
                const nextBtn = document.getElementById('historyNextBtn');
                if (!navEl || !selectEl) return;

                const currentReportDate = document.documentElement.getAttribute('data-report-date') || days[0].date;
                selectEl.innerHTML = '';

                let matchedIdx = days.findIndex(d => d.date === currentReportDate);
                if (matchedIdx < 0 && !historyInArchive) {{
                    matchedIdx = 0;
                }}

                days.forEach((d, idx) => {{
                    const opt = document.createElement('option');
                    opt.value = d.date;
                    const disp = d.display_date || d.date;
                    const latestTag = idx === 0 ? ' ★' : '';
                    const cntTag = typeof d.total_articles === 'number' ? ` (${{d.total_articles}}b)` : '';
                    opt.textContent = `📅 ${{disp}}${{latestTag}}${{cntTag}}`;
                    selectEl.appendChild(opt);
                }});

                if (matchedIdx >= 0) {{
                    selectEl.selectedIndex = matchedIdx;
                }}

                if (prevBtn) prevBtn.disabled = (matchedIdx < 0 || matchedIdx >= days.length - 1);
                if (nextBtn) nextBtn.disabled = (matchedIdx <= 0);
                navEl.style.display = 'inline-flex';

                // Hiện banner khi đang xem bản tin lưu trữ ngày cũ
                const bannerEl = document.getElementById('archiveBanner');
                const bannerTextEl = document.getElementById('archiveBannerText');
                const latestLinkEl = document.getElementById('archiveLatestLink');
                if (bannerEl && historyInArchive && days.length > 0 && currentReportDate !== days[0].date) {{
                    const activeEntry = matchedIdx >= 0 ? days[matchedIdx] : null;
                    const disp = (activeEntry && activeEntry.display_date) || currentReportDate;
                    if (bannerTextEl) {{
                        bannerTextEl.textContent = `📂 Đang xem bản tin lưu trữ ngày ${{disp}} (mới nhất: ${{days[0].display_date || days[0].date}})`;
                    }}
                    if (latestLinkEl) {{
                        latestLinkEl.href = '../index.html';
                    }}
                    bannerEl.style.display = 'flex';
                }}
            }} catch (_err) {{
                // Bỏ qua lặng lẽ nếu không có manifest.json (mở ngoại tuyến hoặc chưa tạo lưu trữ)
            }}
        }}

        // Áp dụng bộ lọc, đồng bộ Back-to-Top và tải lịch sử bản tin khi tải trang
        document.addEventListener('DOMContentLoaded', () => {{
            syncBackToTop();
            applyFilters();
            initHistoryNav();
        }});
    </script>
</body>
</html>
"""
    return full_html


def get_archive_retention_days(retention_days=None):
    """Đọc số ngày giữ lịch sử từ tham số hoặc ARCHIVE_RETENTION_DAYS (mặc định 365 ngày; <=0 = không giới hạn)."""
    if retention_days is not None:
        try:
            return int(retention_days)
        except (TypeError, ValueError):
            return DEFAULT_ARCHIVE_RETENTION_DAYS
    raw = os.environ.get("ARCHIVE_RETENTION_DAYS", "").strip()
    if not raw:
        return DEFAULT_ARCHIVE_RETENTION_DAYS
    try:
        return int(raw)
    except ValueError:
        return DEFAULT_ARCHIVE_RETENTION_DAYS


def _format_display_date(date_str):
    """Đổi YYYY-MM-DD sang DD/MM/YYYY."""
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return date_str


def update_archive_manifest(
    output_dir,
    date_str,
    total_articles,
    cafef_count,
    baodautu_count,
    generated_at_iso,
    ai_analysis=None,
    retention_days=None,
):
    """
    Cập nhật `archive/manifest.json` và tự động dọn các bản lưu cũ hơn `retention_days` (mặc định 365 ngày).
    Trả về `(manifest_path, expired_relative_paths)`.
    """
    archive_dir = os.path.join(output_dir, "archive")
    os.makedirs(archive_dir, exist_ok=True)
    manifest_path = os.path.join(archive_dir, "manifest.json")

    keep_days = get_archive_retention_days(retention_days)
    days_by_date = {}

    # 1. Nạp manifest hiện có (nếu có)
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                existing = json.load(f)
            for item in (existing.get("days") or []):
                d_key = str(item.get("date") or "").strip()
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d_key):
                    days_by_date[d_key] = item
        except Exception:
            pass

    # 2. Quét bổ sung các file archive/YYYY-MM-DD.html đang có trên đĩa
    for fname in os.listdir(archive_dir):
        m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.html", fname)
        if m:
            d_key = m.group(1)
            if d_key not in days_by_date:
                days_by_date[d_key] = {
                    "date": d_key,
                    "display_date": _format_display_date(d_key),
                    "file": f"archive/{d_key}.html",
                }

    # 3. Cập nhật bản ghi của ngày hiện tại
    sentiment_label = ""
    daily_brief = ""
    if isinstance(ai_analysis, dict):
        ms = ai_analysis.get("market_sentiment")
        if isinstance(ms, dict) and ms.get("label"):
            sentiment_label = str(ms.get("label")).strip()
        exec_sum = (ai_analysis.get("executive_summary") or "").strip()
        if exec_sum:
            daily_brief = " ".join(exec_sum.split())
        elif ai_analysis.get("focus_deep_dives"):
            parts = []
            for fd in (ai_analysis.get("focus_deep_dives") or [])[:3]:
                ov = (fd.get("overview") or "").strip()
                if ov:
                    parts.append(ov.split(".")[0].strip())
            daily_brief = ". ".join(parts)
        if len(daily_brief) > 240:
            daily_brief = daily_brief[:237].rstrip() + "..."

    entry = {
        "date": date_str,
        "display_date": _format_display_date(date_str),
        "file": f"archive/{date_str}.html",
        "total_articles": int(total_articles),
        "cafef_count": int(cafef_count),
        "baodautu_count": int(baodautu_count),
        "generated_at": generated_at_iso,
    }
    if sentiment_label:
        entry["sentiment"] = sentiment_label
    if daily_brief:
        entry["brief"] = daily_brief
    if isinstance(ai_analysis, dict) and ai_analysis.get("key_facts"):
        kf = [str(x).strip() for x in ai_analysis["key_facts"] if str(x).strip()][:4]
        if kf:
            entry["key_facts"] = kf
    days_by_date[date_str] = entry

    # 4. Sắp xếp mới nhất trước và dọn các ngày vượt quá retention_days
    sorted_dates = sorted(days_by_date.keys(), reverse=True)
    kept_days = []
    expired_rel_paths = []
    cutoff_str = None
    if keep_days > 0:
        try:
            ref_dt = datetime.strptime(date_str, "%Y-%m-%d")
            cutoff_str = (ref_dt - timedelta(days=keep_days)).strftime("%Y-%m-%d")
        except ValueError:
            cutoff_str = None

    for d_key in sorted_dates:
        if cutoff_str and d_key < cutoff_str:
            expired_rel_paths.append(f"archive/{d_key}.html")
            local_expired = os.path.join(archive_dir, f"{d_key}.html")
            if os.path.isfile(local_expired):
                try:
                    os.remove(local_expired)
                except OSError:
                    pass
            continue
        kept_days.append(days_by_date[d_key])

    manifest_data = {
        "updated_at": generated_at_iso,
        "latest_date": kept_days[0]["date"] if kept_days else date_str,
        "retention_days": keep_days,
        "days": kept_days,
    }
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest_data, f, ensure_ascii=False, indent=2)

    return manifest_path, expired_rel_paths


def export_combined_dashboard_html(
    articles,
    cafef_count,
    baodautu_count,
    output_dir,
    ai_analysis=None,
    generated_time=None,
    retention_days=None,
    crawl_meta=None,
):
    """
    Xuất đồng thời:
    - Dashboard lịch sử theo timestamp (`combined_dashboard_YYYY-MM-DD_HHMMSS.html`)
    - Dashboard cố định (`latest_dashboard.html` & `index.html`)
    - Bản lưu trữ theo ngày (`archive/YYYY-MM-DD.html`) và mục lục `archive/manifest.json`
    """
    os.makedirs(output_dir, exist_ok=True)
    now = generated_time or datetime.now(VN_TZ)
    date_str = now.strftime('%Y-%m-%d')
    time_str = now.strftime('%H%M%S')

    if cafef_count is None:
        cafef_count = sum(1 for a in articles if a.get('source') == 'CafeF')
    if baodautu_count is None:
        baodautu_count = sum(1 for a in articles if a.get('source') == 'Báo Đầu Tư')

    html_filename = f"combined_dashboard_{date_str}_{time_str}.html"
    dashboard_path = os.path.join(output_dir, html_filename)
    latest_path = os.path.join(output_dir, "latest_dashboard.html")
    index_path = os.path.join(output_dir, "index.html")
    archive_dir = os.path.join(output_dir, "archive")
    os.makedirs(archive_dir, exist_ok=True)
    archive_day_path = os.path.join(archive_dir, f"{date_str}.html")

    html_content = generate_html_dashboard(
        articles,
        cafef_count,
        baodautu_count,
        generated_time=now,
        ai_analysis=ai_analysis,
        crawl_meta=crawl_meta,
    )

    for target in (dashboard_path, latest_path, index_path, archive_day_path):
        with open(target, 'w', encoding='utf-8') as f:
            f.write(html_content)

    update_archive_manifest(
        output_dir=output_dir,
        date_str=date_str,
        total_articles=len(articles),
        cafef_count=cafef_count,
        baodautu_count=baodautu_count,
        generated_at_iso=now.isoformat(),
        ai_analysis=ai_analysis,
        retention_days=retention_days,
    )

    return dashboard_path

if __name__ == '__main__':
    reports_dir = os.path.join(os.path.dirname(__file__), "reports")
    json_files = [os.path.join(reports_dir, f) for f in os.listdir(reports_dir) if f.startswith('combined_digest_') and f.endswith('.json')]
    if json_files:
        latest = max(json_files, key=os.path.getmtime)
        print(f"Loading test data from: {latest}")
        with open(latest, 'r', encoding='utf-8') as f:
            data = json.load(f)
        out_path = export_combined_dashboard_html(data, None, None, reports_dir)
        print(f"Generated test dashboard at: {out_path}")
