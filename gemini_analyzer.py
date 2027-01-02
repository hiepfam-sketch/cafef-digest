#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gemini Analyzer (Lightweight Editorial Mode) for CafeF & Báo Đầu Tư Digest
Tối ưu tốc độ & độ ổn định cho HP t520 (< 100 MB RAM):
- Python thuần tự lọc tin trùng giữa 2 báo (~0.05s, 0 token).
- Gemini (`gemini-4-hydrogen`, mặc định `thinking_level="low"`, hỗ trợ `"medium"`)
  chỉ đọc ~50 tiêu đề nổi bật cân bằng 7 trụ cột & 2 báo để tập trung làm 3 việc
  giá trị nhất: Tóm tắt điều hành, Top 5-8 tin quan trọng nhất, Nhận định nhóm ngành.
- Python >= 3.10 có `google-genai`: dùng SDK `client.interactions.create`.
- Python < 3.10 hoặc chưa cài SDK: tự gọi REST API bằng `urllib.request`.
- Tự động retry khi gặp lỗi 503/429/timeout và chuyển sang model dự phòng
  `gemini-3.5-flash-lite` nếu model chính quá tải; fallback an toàn về Dashboard
  tiêu chuẩn nếu thiếu GEMINI_API_KEY hoặc lỗi mạng.
"""

import os
import re
import sys
import json
import time
import urllib.request
import urllib.error
from difflib import SequenceMatcher
from datetime import datetime

DEFAULT_MODEL = "gemini-4-hydrogen"
FALLBACK_MODEL = "gemini-3.5-flash-lite"
DEFAULT_THINKING_LEVEL = "low"
VALID_THINKING_LEVELS = ("low", "medium")
INTERACTIONS_REST_URL = "https://generativelanguage.googleapis.com/v1/interactions"

# Chỉ gửi ~50 tiêu đề nổi bật cân bằng 7 trụ cột để giảm >75% token và phản hồi trong ~5-15 giây
MAX_ARTICLES_FOR_AI = 50
DEFAULT_TIMEOUT_SEC = 180
RETRY_DELAYS_SEC = (10, 25)

# Cấu hình Local AI (Galaxy Fold 5 LiteRT-LM OpenAI-compatible Server)
DEFAULT_LOCAL_AI_MODEL = "qwen3_4b_mixed_int4.litertlm"
DEFAULT_LOCAL_AI_API_KEY = "fold5-local"
MAX_ARTICLES_FOR_LOCAL_AI = 30
DEFAULT_LOCAL_AI_MAX_TOKENS = 1536
DEFAULT_LOCAL_AI_HEALTH_TIMEOUT = 5


def load_dotenv_file(env_path=None):
    """Nạp tệp .env thuần Python (không cần python-dotenv), không ghi đè biến đã có."""
    if env_path is None:
        env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.isfile(env_path):
        return False
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if (val.startswith('"') and val.endswith('"')) or (
                    val.startswith("'") and val.endswith("'")
                ):
                    val = val[1:-1]
                if key and key not in os.environ:
                    os.environ[key] = val
        return True
    except Exception as e:
        print(f"[!] Không thể đọc tệp .env: {e}")
        return False


def _normalize_title(title):
    """Chuẩn hóa tiêu đề để so sánh trùng lặp nhanh bằng Python."""
    text = (title or "").lower().strip()
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _titles_are_duplicate(norm_a, words_a, norm_b, words_b):
    """Kiểm tra 2 tiêu đề có nói về cùng một tin/sự kiện trùng lặp hay không."""
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True
    if not words_a or not words_b:
        return False

    # Lọc nhanh bằng Jaccard trên tập từ
    inter = len(words_a & words_b)
    union = len(words_a | words_b)
    jaccard = inter / union if union else 0.0
    if jaccard >= 0.68:
        return True
    if jaccard < 0.35:
        return False

    # Kiểm tra sâu hơn bằng SequenceMatcher cho các trường hợp gần giống
    ratio = SequenceMatcher(None, norm_a, norm_b).ratio()
    return ratio >= 0.78


def deduplicate_articles_local(articles):
    """
    Lọc tin trùng tiêu đề giữa CafeF & Báo Đầu Tư bằng Python thuần (~0.05s, 0 token).
    Ưu tiên giữ bản có phần tóm tắt (summary) đầy đủ hơn.
    Trả về tuple `(deduped_articles, removed_count)`.
    """
    if not articles:
        return articles, 0

    kept = []
    kept_meta = []  # (norm_title, word_set)
    removed = 0

    for art in articles:
        norm = _normalize_title(art.get("title", ""))
        words = set(w for w in norm.split() if len(w) > 1)

        dup_pos = -1
        for i, (k_norm, k_words) in enumerate(kept_meta):
            if _titles_are_duplicate(norm, words, k_norm, k_words):
                dup_pos = i
                break

        if dup_pos >= 0:
            removed += 1
            # Giữ bản nào có summary đầy đủ hơn
            existing_sum = (kept[dup_pos].get("summary") or "").strip()
            new_sum = (art.get("summary") or "").strip()
            if len(new_sum) > len(existing_sum) + 20:
                kept[dup_pos] = art
                kept_meta[dup_pos] = (norm, words)
        else:
            kept.append(art)
            kept_meta.append((norm, words))

    return kept, removed


def _build_response_schema(categories):
    """JSON Schema gọn nhẹ — Gemini chỉ làm đúng 3 việc biên tập giá trị nhất."""
    return {
        "type": "object",
        "properties": {
            "executive_summary": {
                "type": "string",
                "description": "Đoạn tóm tắt điều hành súc tích (3-4 câu tiếng Việt) khái quát bức tranh kinh tế, tài chính, chứng khoán và đầu tư 24h qua."
            },
            "key_takeaways": {
                "type": "array",
                "items": {"type": "string"},
                "description": "3 đến 5 gạch đầu dòng điểm nhấn quan trọng nhất trong ngày, mỗi ý 1 câu ngắn gọn."
            },
            "top_stories": {
                "type": "array",
                "description": "5 đến 8 tin tức quan trọng nhất đáng đọc nhất trong 24h qua, chọn theo id bài viết gốc.",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer", "description": "ID số nguyên của bài viết từ danh sách đầu vào."},
                        "reason": {"type": "string", "description": "Lý do ngắn gọn (1 câu) vì sao tin này quan trọng với nhà đầu tư / doanh nghiệp."}
                    },
                    "required": ["id", "reason"]
                }
            },
            "sector_insights": {
                "type": "array",
                "description": "Nhận định ngắn (1 câu) cho từng nhóm ngành/trụ cột có tin nổi bật.",
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "enum": list(categories)
                        },
                        "insight": {
                            "type": "string",
                            "description": "Nhận định ngắn gọn (1 câu) phản ánh diễn biến thực tế trong 24h qua của nhóm ngành này."
                        }
                    },
                    "required": ["category", "insight"]
                }
            }
        },
        "required": [
            "executive_summary",
            "key_takeaways",
            "top_stories",
            "sector_insights"
        ]
    }


def _select_representative_indices(articles, categories, max_count=MAX_ARTICLES_FOR_AI):
    """
    Chọn tối đa ~50 bài tiêu biểu cân bằng đều trên cả 7 trụ cột và xen kẽ 2 báo
    (CafeF & Báo Đầu Tư), giữ nguyên index gốc trong mảng `articles`.
    """
    if len(articles) <= max_count:
        return list(range(len(articles)))

    # Gom index theo từng trụ cột, trong mỗi trụ cột xen kẽ CafeF và Báo Đầu Tư
    buckets = []
    for cat in categories:
        cat_cafef = [i for i, a in enumerate(articles) if a.get("std_category") == cat and a.get("source") == "CafeF"]
        cat_bdt = [i for i, a in enumerate(articles) if a.get("std_category") == cat and a.get("source") != "CafeF"]
        interleaved = []
        max_len = max(len(cat_cafef), len(cat_bdt))
        for k in range(max_len):
            if k < len(cat_cafef):
                interleaved.append(cat_cafef[k])
            if k < len(cat_bdt):
                interleaved.append(cat_bdt[k])
        if interleaved:
            buckets.append(interleaved)

    # Round-robin lấy đều từng trụ cột cho tới khi đủ max_count
    selected = []
    selected_set = set()
    round_idx = 0
    while len(selected) < max_count:
        added_in_round = False
        for b in buckets:
            if round_idx < len(b):
                idx = b[round_idx]
                if idx not in selected_set:
                    selected.append(idx)
                    selected_set.add(idx)
                    added_in_round = True
                    if len(selected) >= max_count:
                        break
        if not added_in_round:
            break
        round_idx += 1

    return sorted(selected)


def _build_lightweight_headlines_payload(articles, categories, max_count=MAX_ARTICLES_FOR_AI):
    """Chỉ gửi ID, nguồn, trụ cột và tiêu đề nổi bật (không gửi summary dài)."""
    selected_indices = _select_representative_indices(articles, categories, max_count)
    compact = []
    for idx in selected_indices:
        art = articles[idx]
        compact.append({
            "id": idx,
            "src": "CF" if art.get("source") == "CafeF" else "BDT",
            "cat": art.get("std_category", ""),
            "title": (art.get("title") or "").strip(),
        })
    return compact


def _extract_text_from_rest_response(resp_json):
    """Trích xuất văn bản trả về từ JSON của Interactions REST API."""
    if not isinstance(resp_json, dict):
        return ""

    steps = resp_json.get("steps")
    if isinstance(steps, list):
        texts = []
        for step in steps:
            if isinstance(step, dict) and step.get("type") == "model_output":
                for item in step.get("content", []):
                    if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                        texts.append(item["text"])
        if texts:
            return "".join(texts).strip()

    outputs = resp_json.get("outputs")
    if isinstance(outputs, list):
        texts = []
        for out in outputs:
            if isinstance(out, dict) and out.get("type") == "text" and out.get("text"):
                texts.append(out["text"])
        if texts:
            return "".join(texts).strip()

    return ""


def _call_gemini_sdk(api_key, model, thinking_level, system_instruction, user_prompt, schema, timeout_sec=DEFAULT_TIMEOUT_SEC):
    """Gọi Gemini Interactions API bằng SDK `google-genai` (Python >= 3.10)."""
    from google import genai

    client = genai.Client(
        api_key=api_key,
        http_options={"timeout": timeout_sec * 1000}
    )
    interaction = client.interactions.create(
        model=model,
        system_instruction=system_instruction,
        input=user_prompt,
        store=False,
        generation_config={
            "thinking_level": thinking_level,
        },
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema": schema,
        },
    )
    return (interaction.output_text or "").strip()


def _call_gemini_rest(api_key, model, thinking_level, system_instruction, user_prompt, schema, timeout_sec=DEFAULT_TIMEOUT_SEC):
    """Gọi trực tiếp Gemini Interactions REST API bằng `urllib.request` (không cần thư viện ngoài)."""
    payload = {
        "model": model,
        "system_instruction": system_instruction,
        "input": user_prompt,
        "store": False,
        "generation_config": {
            "thinking_level": thinking_level,
        },
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": schema,
        },
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        INTERACTIONS_REST_URL,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "x-goog-api-key": api_key,
            "User-Agent": "cafef-digest/2.1",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            resp_json = json.loads(raw)
            return _extract_text_from_rest_response(resp_json)
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code} {e.reason}: {err_body}") from e


def _strip_json_fences(text):
    """Gỡ markdown code fence nếu có trước khi parse JSON."""
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _select_transport():
    """Chọn SDK cho Python >= 3.10 nếu có cài google-genai, ngược lại dùng REST urllib."""
    if sys.version_info >= (3, 10):
        try:
            import google.genai  # noqa: F401
            return "sdk"
        except ImportError:
            return "rest"
    return "rest"


def _is_retryable_error(err):
    """Kiểm tra lỗi tạm thời nên thử lại (503 high demand, 429 rate limit, timeout)."""
    msg = f"{type(err).__name__}: {err}".lower()
    retry_signals = (
        "503",
        "429",
        "service_unavailable",
        "high demand",
        "temporarily unavailable",
        "overloaded",
        "timeout",
        "timed out",
    )
    return any(sig in msg for sig in retry_signals)


def _invoke_once(transport, api_key, model_name, thinking_level, system_instruction, user_prompt, schema, timeout_sec):
    """Gọi 1 lượt Gemini qua SDK hoặc REST."""
    if transport == "sdk":
        return _call_gemini_sdk(
            api_key, model_name, thinking_level,
            system_instruction, user_prompt, schema, timeout_sec=timeout_sec
        )
    return _call_gemini_rest(
        api_key, model_name, thinking_level,
        system_instruction, user_prompt, schema, timeout_sec=timeout_sec
    )


def _normalize_local_ai_base_url(raw_url):
    """Chuẩn hóa URL gốc OpenAI-compatible (luôn kết thúc bằng /v1)."""
    url = (raw_url or "").strip().rstrip("/")
    if not url:
        return ""
    if url.endswith("/chat/completions"):
        url = url[:-len("/chat/completions")].rstrip("/")
    if not url.endswith("/v1"):
        url = url + "/v1"
    return url


def _strip_thinking_and_extract_json(text):
    """Gỡ thẻ <think>...</think>, markdown fence và trích xuất JSON object từ output model local."""
    cleaned = (text or "").strip()
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL | re.IGNORECASE).strip()
    cleaned = _strip_json_fences(cleaned)
    if cleaned.startswith("{") and cleaned.endswith("}"):
        return cleaned
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start:end + 1]
    return cleaned


def _check_local_ai_health(base_url, timeout_sec=DEFAULT_LOCAL_AI_HEALTH_TIMEOUT):
    """Kiểm tra nhanh GET /health trên Fold 5 để tránh chờ lâu khi máy offline."""
    root_url = base_url[:-3] if base_url.endswith("/v1") else base_url
    health_url = f"{root_url.rstrip('/')}/health"
    req = urllib.request.Request(
        health_url,
        method="GET",
        headers={"User-Agent": "cafef-digest/2.2"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def _call_local_ai_chat(
    base_url,
    api_key,
    model,
    system_instruction,
    user_prompt,
    timeout_sec=DEFAULT_TIMEOUT_SEC,
    max_tokens=DEFAULT_LOCAL_AI_MAX_TOKENS,
    enable_thinking=False,
    temperature=0.2,
):
    """Gọi OpenAI-compatible POST /v1/chat/completions trên Fold 5 LiteRT-LM Server (thuần urllib)."""
    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": float(temperature),
        "top_p": 0.95,
        "max_tokens": int(max_tokens),
        "stream": False,
        "enable_thinking": bool(enable_thinking),
    }
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": "cafef-digest/2.2",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(endpoint, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            resp_json = json.loads(raw)
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code} {e.reason}: {err_body}") from e

    choices = resp_json.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        raise ValueError("Phản hồi Local AI không chứa choices.")
    message = choices[0].get("message") or {}
    return (message.get("content") or "").strip()


FOCUS_TRACKS = (
    {
        "key": "banking",
        "title": "Tài chính – Ngân hàng & Chứng khoán",
        "icon": "🏦",
        "primary_category": "Thị trường Chứng khoán & Tài chính - Ngân hàng",
        "keywords": (
            "ngân hàng", "lãi suất", "tín dụng", "tỷ giá", "nhnn", "ngân hàng nhà nước",
            "trái phiếu", "thanh khoản", "nợ xấu", "vn-index", "chứng khoán", "khối ngoại",
            "huy động", "cho vay", "tài chính", "cổ phiếu", "bảo hiểm", "tiền tệ",
        ),
        "focus_hint": "lãi suất huy động/cho vay, tăng trưởng tín dụng, tỷ giá, thanh khoản, điều hành NHNN, nợ xấu, trái phiếu và dòng tiền chứng khoán/ngân hàng",
        "max_articles": 14,
    },
    {
        "key": "public_investment",
        "title": "Đầu tư Công & Hạ tầng",
        "icon": "🏗️",
        "primary_category": "Kinh tế Vĩ mô, Đầu tư & Chính sách",
        "keywords": (
            "đầu tư công", "giải ngân", "cao tốc", "sân bay", "cảng biển", "đường sắt",
            "hạ tầng", "vốn oda", "oda", "khởi công", "khánh thành", "đại dự án",
            "ngân sách", "vốn nhà nước", "vành đai", "cầu đường", "giao thông", "quy hoạch",
        ),
        "focus_hint": "tiến độ giải ngân vốn đầu tư công, các đại dự án cao tốc/sân bay/cảng biển/đường sắt, vốn ODA, tháo gỡ thủ tục và tác động lan tỏa hạ tầng",
        "max_articles": 12,
    },
    {
        "key": "fdi",
        "title": "Đầu tư Nước ngoài (FDI)",
        "icon": "🌍",
        "primary_category": "Kinh tế Vĩ mô, Đầu tư & Chính sách",
        "keywords": (
            "fdi", "vốn ngoại", "đầu tư nước ngoài", "nhà đầu tư nước ngoài", "vốn đăng ký",
            "khu công nghiệp", "khu kinh tế", "tập đoàn nước ngoài", "bán dẫn", "chuỗi cung ứng",
            "hợp tác đầu tư", "dự án nước ngoài", "vốn fdi", "rót vốn", "nhà máy", "xúc tiến đầu tư",
        ),
        "focus_hint": "dòng vốn FDI đăng ký và giải ngân, dự án mới của tập đoàn nước ngoài, bất động sản khu công nghiệp, chuỗi cung ứng bán dẫn/công nghệ và môi trường thu hút đầu tư",
        "max_articles": 12,
    },
    {
        "key": "real_estate",
        "title": "Bất động sản & Khu công nghiệp",
        "icon": "🏙️",
        "primary_category": "Bất động sản & Hạ tầng đô thị",
        "keywords": (
            "bất động sản", "địa ốc", "khu công nghiệp", "nhà ở xã hội", "chung cư",
            "đất đai", "đấu giá đất", "trái phiếu bất động sản", "tín dụng bất động sản",
            "khu đô thị", "quy hoạch đô thị", "luật đất đai", "bảng giá đất", "căn hộ",
        ),
        "focus_hint": "tín dụng và trái phiếu bất động sản, bất động sản khu công nghiệp đón vốn FDI, nguồn cung nhà ở xã hội/chung cư, bảng giá đất và pháp lý đất đai",
        "max_articles": 10,
    },
)


def _map_article_brief(art):
    """Tạo dict ngắn gọn cho bài viết kèm link gốc."""
    pub_val = art.get("pub_date")
    if isinstance(pub_val, datetime):
        pub_str = pub_val.strftime("%H:%M • %d/%m")
    elif pub_val:
        pub_str = str(pub_val)[:16]
    else:
        pub_str = ""
    return {
        "title": art.get("title", ""),
        "url": art.get("url", "#"),
        "source": art.get("source", ""),
        "std_category": art.get("std_category", ""),
        "pub_date_str": pub_str,
    }


def _normalize_impact_label(raw_impact):
    """Chuẩn hóa nhãn tác động về 1 trong 3 giá trị: Tích cực / Tiêu cực / Trung tính."""
    val = (raw_impact or "").strip().lower()
    if any(k in val for k in ("tích cực", "positive", "khả quan", "thuận lợi", "tăng")):
        return "Tích cực"
    if any(k in val for k in ("tiêu cực", "negative", "rủi ro", "áp lực", "thận trọng", "giảm")):
        return "Tiêu cực"
    if val:
        return "Trung tính"
    return ""


def _format_ai_analysis_result(
    parsed,
    deduped_articles,
    category_list,
    original_count,
    local_dups_removed,
    chosen_model,
    chosen_thinking,
    transport,
    focus_deep_dives=None,
):
    """Ánh xạ JSON kết quả AI thành cấu trúc chuẩn dùng cho Dashboard HTML & Email."""
    top_stories = []
    seen_top_ids = set()
    for item in parsed.get("top_stories") or []:
        if not isinstance(item, dict):
            continue
        idx = item.get("id")
        if isinstance(idx, str) and idx.strip().isdigit():
            idx = int(idx.strip())
        reason = (item.get("reason") or item.get("analysis") or "").strip()
        impact = _normalize_impact_label(item.get("impact") or "")
        affected = (item.get("affected_sectors") or item.get("sectors") or "").strip()
        if isinstance(idx, int) and 0 <= idx < len(deduped_articles) and idx not in seen_top_ids:
            seen_top_ids.add(idx)
            brief = _map_article_brief(deduped_articles[idx])
            brief["reason"] = reason
            if impact:
                brief["impact"] = impact
            if affected:
                brief["affected_sectors"] = affected
            top_stories.append(brief)

    valid_cats = set(category_list)
    sector_insights = {}
    for item in parsed.get("sector_insights") or []:
        if not isinstance(item, dict):
            continue
        cat = item.get("category")
        insight = (item.get("insight") or "").strip()
        if cat in valid_cats and insight:
            sector_insights[cat] = insight

    executive_summary = (parsed.get("executive_summary") or "").strip()
    key_takeaways = [
        str(k).strip() for k in (parsed.get("key_takeaways") or [])
        if str(k).strip()
    ]
    opportunities = [
        str(k).strip() for k in (parsed.get("opportunities") or [])
        if str(k).strip()
    ]
    risks = [
        str(k).strip() for k in (parsed.get("risks") or [])
        if str(k).strip()
    ]
    hot_topics = [
        str(k).strip() for k in (parsed.get("hot_topics") or [])
        if str(k).strip()
    ][:8]
    trend_vs_history = [
        str(k).strip() for k in (parsed.get("trend_vs_history") or [])
        if str(k).strip()
    ][:4]

    raw_sentiment = parsed.get("market_sentiment")
    market_sentiment = None
    if isinstance(raw_sentiment, dict):
        s_label = (raw_sentiment.get("label") or "").strip()
        s_reason = (raw_sentiment.get("reason") or "").strip()
        if s_label or s_reason:
            market_sentiment = {"label": s_label or "Trung tính", "reason": s_reason}
    elif isinstance(raw_sentiment, str) and raw_sentiment.strip():
        market_sentiment = {"label": raw_sentiment.strip(), "reason": ""}

    result = {
        "model": chosen_model,
        "thinking_level": chosen_thinking,
        "transport": transport,
        "original_count": original_count,
        "duplicates_removed": local_dups_removed,
        "categories_refined": 0,
        "executive_summary": executive_summary,
        "key_takeaways": key_takeaways,
        "top_stories": top_stories,
        "sector_insights": sector_insights,
    }
    if market_sentiment:
        result["market_sentiment"] = market_sentiment
    if opportunities:
        result["opportunities"] = opportunities
    if risks:
        result["risks"] = risks
    if hot_topics:
        result["hot_topics"] = hot_topics
    if trend_vs_history:
        result["trend_vs_history"] = trend_vs_history
    if focus_deep_dives:
        result["focus_deep_dives"] = focus_deep_dives
    return result


def _normalize_score(raw_score):
    """Chuẩn hóa điểm quan trọng tài chính về số nguyên 0..10 (trả về None nếu không hợp lệ)."""
    if raw_score is None or isinstance(raw_score, bool):
        return None
    if isinstance(raw_score, (int, float)):
        val = int(round(raw_score))
        return max(0, min(10, val))
    s = str(raw_score).strip()
    m = re.search(r'\d+', s)
    if not m:
        return None
    val = int(m.group(0))
    return max(0, min(10, val))


def _load_recent_history_context(history_dir, current_date_str=None, max_days=5, max_chars=900):
    """
    Đọc `archive/manifest.json` và trích tóm tắt siêu gọn của 3-5 ngày trước đó
    để đối chiếu diễn biến (giới hạn chặt ký tự cho Fold 5 4096 tokens).
    Trả về `(history_text, days_loaded)`.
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
    days = data.get("days") or []
    lines = []
    total_chars = 0

    for item in days:
        if not isinstance(item, dict):
            continue
        d_key = str(item.get("date") or "").strip()
        if not d_key or d_key >= today_str:
            continue
        brief = (item.get("brief") or "").strip()
        if not brief:
            continue
        if len(brief) > 200:
            brief = brief[:197].rstrip() + "..."
        disp = (item.get("display_date") or d_key).strip()
        sent = (item.get("sentiment") or "").strip()
        sent_part = f" ({sent})" if sent else ""
        line = f"- {disp}{sent_part}: {brief}"
        if lines and total_chars + len(line) + 1 > max_chars:
            break
        lines.append(line)
        total_chars += len(line) + 1
        if len(lines) >= max_days:
            break

    return "\n".join(lines), len(lines)


def _format_lines_from_indices(articles, indices, summary_max_len=140, max_chars=3600):
    """Định dạng danh sách bài từ danh sách index gốc thành text siêu gọn dưới ngưỡng max_chars."""
    lines = []
    total_chars = 0
    used_indices = []
    for idx in indices:
        art = articles[idx]
        src = "CF" if art.get("source") == "CafeF" else "BDT"
        title = (art.get("title") or "").strip()
        if len(title) > 120:
            title = title[:117].rstrip() + "..."
        summary = (art.get("summary") or "").strip()
        if summary_max_len > 0 and summary:
            if len(summary) > summary_max_len:
                summary = summary[:summary_max_len - 3].rstrip() + "..."
            line = f"[{idx}] {src} | {title} — {summary}"
        else:
            line = f"[{idx}] {src} | {title}"

        if lines and total_chars + len(line) + 1 > max_chars:
            break
        lines.append(line)
        total_chars += len(line) + 1
        used_indices.append(idx)
    return "\n".join(lines), used_indices


def _build_compact_text_lines(articles, categories, max_count=25, summary_max_len=80, max_chars=4200):
    """
    Tạo danh sách dạng dòng text siêu gọn (không lặp JSON key hay tên trụ cột dài)
    để luôn nằm an toàn dưới giới hạn 4096 tokens của mô hình local trên Fold 5.
    """
    selected_indices = _select_representative_indices(articles, categories, max_count)
    text, used_indices = _format_lines_from_indices(
        articles, selected_indices, summary_max_len=summary_max_len, max_chars=max_chars
    )
    return text, len(used_indices)


def _build_rich_articles_payload(articles, categories, max_count=25, summary_max_len=80):
    """Giữ tương thích: trả về chuỗi text gọn cho prompt Local AI."""
    text, _ = _build_compact_text_lines(
        articles, categories, max_count=max_count, summary_max_len=summary_max_len
    )
    return text


def _select_focus_indices(articles, track):
    """
    Chọn bài viết liên quan nhất cho từng mảng trọng tâm (Ngân hàng / Đầu tư công / FDI).
    Ưu tiên bài khớp nhiều từ khóa chuyên sâu nhất, sau đó tới bài thuộc trụ cột chính.
    """
    keywords = track["keywords"]
    primary_cat = track["primary_category"]
    max_articles = track["max_articles"]

    scored = []
    for idx, art in enumerate(articles):
        text = f"{art.get('title', '')} {art.get('summary', '')}".lower()
        kw_hits = sum(1 for kw in keywords if kw in text)
        in_primary = 1 if art.get("std_category") == primary_cat else 0
        if kw_hits > 0:
            # Ưu tiên bài khớp nhiều từ khóa trọng tâm, giữ thứ tự mới nhất khi hòa điểm
            scored.append((kw_hits * 3 + in_primary, -idx, idx))
        elif in_primary and track["key"] == "banking":
            scored.append((1, -idx, idx))

    # Nếu mảng Đầu tư công / FDI ngày đó ít bài khớp từ khóa trực tiếp, bổ sung bài vĩ mô liên quan
    if len(scored) < 4:
        existing = {x[2] for x in scored}
        for idx, art in enumerate(articles):
            if idx not in existing and art.get("std_category") == primary_cat:
                scored.append((0, -idx, idx))
                if len(scored) >= min(6, max_articles):
                    break

    scored.sort(reverse=True)
    return [x[2] for x in scored[:max_articles]]


def _is_context_too_long_error(err):
    """Phát hiện lỗi vượt quá giới hạn token đầu vào (4096 tokens) trên Fold 5."""
    msg = f"{type(err).__name__}: {err}".lower()
    return "too long" in msg or "maximum number of tokens" in msg or "context length" in msg


def _parse_json_lenient(raw_text):
    """Parse JSON từ Local AI có tự sửa lỗi vặt thường gặp (trailing comma, control char)."""
    cleaned = _strip_thinking_and_extract_json(raw_text)
    if not cleaned:
        raise ValueError("Phản hồi từ Local AI trống.")
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        # Thử dọn trailing commas trước } hoặc ] và chuẩn hóa dấu ngoặc kép thông minh
        repaired = re.sub(r",\s*([}\]])", r"\1", cleaned)
        repaired = repaired.replace("\u201c", '"').replace("\u201d", '"')
        parsed = json.loads(repaired)
    if not isinstance(parsed, dict):
        raise ValueError("Dữ liệu JSON từ Local AI không phải object.")
    return parsed


def _call_local_json_safe(
    base_url,
    api_key,
    model_name,
    system_instruction,
    prompt_builder,
    budgets,
    timeout_sec,
    max_tokens,
    enable_thinking,
    log_prefix="",
):
    """
    Gọi Local AI trả JSON với cơ chế:
    - Tự rút gọn ngân sách ký tự nếu vượt quá 4096 tokens.
    - Tự thử lại 1 lần nếu model sinh JSON lỗi cú pháp.
    """
    last_err = None
    for attempt_idx, budget in enumerate(budgets, 1):
        user_prompt, desc = prompt_builder(*budget)
        if log_prefix:
            print(f"[*] {log_prefix} ({desc}, ~{len(user_prompt)} ký tự)...")
        try:
            raw_text = _call_local_ai_chat(
                base_url=base_url,
                api_key=api_key,
                model=model_name,
                system_instruction=system_instruction,
                user_prompt=user_prompt,
                timeout_sec=timeout_sec,
                max_tokens=max_tokens,
                enable_thinking=enable_thinking,
            )
            return _parse_json_lenient(raw_text)
        except Exception as err:
            last_err = err
            if attempt_idx < len(budgets) and _is_context_too_long_error(err):
                print("[!] Prompt vượt giới hạn 4096 tokens -> Tự động rút gọn và thử lại...")
                continue
            if attempt_idx < len(budgets) and isinstance(err, (json.JSONDecodeError, ValueError)):
                print(f"[!] Local AI trả JSON chưa hợp lệ ({type(err).__name__}) -> Tự thử lại với bản gọn hơn...")
                continue
            raise
    raise last_err if last_err else RuntimeError("Local AI không trả về kết quả.")


def _try_local_ai(
    deduped_articles,
    category_list,
    original_count,
    local_dups_removed,
    history_dir=None,
    current_date_str=None,
):
    """
    Phân tích bằng Fold 5 Local AI (OpenAI-compatible, giới hạn ngữ cảnh 4096 tokens/lượt).
    Hỗ trợ 2 chế độ qua `LOCAL_AI_MODE`:
    - `full` (mặc định — Deep Multi-Pass Focus-First):
      + Lượt 1-3: Phân tích chuyên sâu 3 mảng trọng tâm:
        1) Tài chính – Ngân hàng & Chứng khoán
        2) Đầu tư Công & Hạ tầng
        3) Đầu tư Nước ngoài (FDI)
      + Lượt tiếp theo: Phân tích chi tiết từng trụ cột bổ trợ còn lại có tin (2-3 câu/ngành).
      + Lượt cuối (Reduce): Tổng hợp Điều hành, Tâm lý thị trường, Cơ hội/Rủi ro,
        Chủ đề nóng và chốt Top 6-8 tin quan trọng nhất kèm nhãn tác động.
    - `lite`: 1 lượt nhanh với ~20 tiêu đề ngắn.
    """
    raw_base_url = (
        os.environ.get("LOCAL_AI_BASE_URL")
        or os.environ.get("OPENAI_API_BASE")
        or ""
    ).strip()
    base_url = _normalize_local_ai_base_url(raw_base_url)
    if not base_url:
        return None

    api_key = (
        os.environ.get("LOCAL_AI_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or DEFAULT_LOCAL_AI_API_KEY
    ).strip()
    model_name = (
        os.environ.get("LOCAL_AI_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or DEFAULT_LOCAL_AI_MODEL
    ).strip()
    local_mode = (os.environ.get("LOCAL_AI_MODE") or "verified").strip().lower()
    if local_mode not in ("verified", "full", "legacy", "lite"):
        local_mode = "verified"

    default_max_art = 25 if local_mode != "lite" else 20
    default_max_tok = 1152 if local_mode != "lite" else 768

    try:
        max_articles = int(os.environ.get("LOCAL_AI_MAX_ARTICLES", default_max_art))
    except ValueError:
        max_articles = default_max_art
    max_articles = max(10, min(max_articles, 35))

    try:
        fact_articles = int(os.environ.get("LOCAL_AI_FACT_ARTICLES", "36"))
    except ValueError:
        fact_articles = 36
    fact_articles = max(15, min(fact_articles, 60))

    try:
        cooldown_sec = float(os.environ.get("LOCAL_AI_COOLDOWN_SEC", "1.5"))
    except ValueError:
        cooldown_sec = 1.5
    cooldown_sec = max(0.0, min(cooldown_sec, 15.0))

    try:
        max_tokens = int(os.environ.get("LOCAL_AI_MAX_TOKENS", default_max_tok))
    except ValueError:
        max_tokens = default_max_tok
    try:
        timeout_sec = int(os.environ.get("LOCAL_AI_TIMEOUT_SEC", DEFAULT_TIMEOUT_SEC))
    except ValueError:
        timeout_sec = DEFAULT_TIMEOUT_SEC
    enable_thinking = os.environ.get("LOCAL_AI_ENABLE_THINKING", "false").strip().lower() in ("1", "true", "yes")

    print(f"[*] Kiểm tra kết nối Local AI (Fold 5): {base_url} ...")
    if not _check_local_ai_health(base_url):
        print(f"[!] Không thể kết nối tới Local AI tại {base_url} (/health không phản hồi).")
        return None

    system_instruction = (
        "Bạn là chuyên gia phân tích tài chính - ngân hàng và đầu tư (đầu tư công & FDI) tại Việt Nam. "
        "Chỉ trả về DUY NHẤT 1 JSON object hợp lệ, không thêm lời giải thích ngoài JSON, không bịa số liệu."
    )

    try:
        if local_mode in ("verified", "full"):
            from verified_ai_pipeline import run_verified_local_ai_pipeline

            return run_verified_local_ai_pipeline(
                deduped_articles=deduped_articles,
                category_list=category_list,
                original_count=original_count,
                local_dups_removed=local_dups_removed,
                base_url=base_url,
                api_key=api_key,
                model_name=model_name,
                timeout_sec=timeout_sec,
                enable_thinking=enable_thinking,
                focus_tracks=FOCUS_TRACKS,
                call_chat_fn=_call_local_ai_chat,
                parse_json_fn=_parse_json_lenient,
                map_article_brief_fn=_map_article_brief,
                history_dir=history_dir,
                current_date_str=current_date_str,
                max_fact_articles=fact_articles,
                cooldown_sec=cooldown_sec,
            )

        if local_mode == "lite":
            cats_text = "; ".join(category_list)

            def _lite_builder(n_art, char_cap):
                lines_text, used = _build_compact_text_lines(
                    deduped_articles, category_list,
                    max_count=n_art, summary_max_len=0, max_chars=char_cap
                )
                prompt = (
                    "Dựa vào tiêu đề 24h (CF=CafeF, BDT=Báo Đầu Tư), trả về JSON:\n"
                    '{"executive_summary":"3 câu tổng quan ưu tiên tài chính - ngân hàng và đầu tư công/FDI",'
                    '"key_takeaways":["ý 1","ý 2","ý 3"],'
                    '"top_stories":[{"id":0,"impact":"Tích cực","reason":"1 câu lý do"}],'
                    '"sector_insights":[{"category":"tên trụ cột","insight":"1 câu"}]}\n'
                    f"Trụ cột: {cats_text}\n\n"
                    + lines_text
                )
                return prompt, f"{used}/{len(deduped_articles)} tiêu đề"

            parsed = _call_local_json_safe(
                base_url, api_key, model_name, system_instruction,
                _lite_builder,
                budgets=[(max_articles, 3800), (max(10, max_articles // 2), 2400)],
                timeout_sec=timeout_sec,
                max_tokens=max_tokens,
                enable_thinking=enable_thinking,
                log_prefix=f"Local AI '{model_name}' (mode=lite)",
            )
            badge_label = "local-lite" if not enable_thinking else "local-lite-think"
            ai_analysis = _format_ai_analysis_result(
                parsed=parsed,
                deduped_articles=deduped_articles,
                category_list=category_list,
                original_count=original_count,
                local_dups_removed=local_dups_removed,
                chosen_model=model_name,
                chosen_thinking=badge_label,
                transport="local-ai",
            )
            print(
                f"[✓] Local AI ({model_name}, mode=lite) hoàn tất: chọn {len(ai_analysis['top_stories'])} tin trọng tâm, "
                f"{len(ai_analysis['sector_insights'])} nhận định nhóm ngành."
            )
            return ai_analysis

        # === CHẾ ĐỘ FULL (DEEP MULTI-PASS FOCUS-FIRST) ===
        focus_deep_dives = []
        sector_insights_map = {}
        candidate_ids = []
        candidate_id_set = set()

        # Giai đoạn 1: Phân tích chuyên sâu 3 mảng trọng tâm (Ngân hàng, Đầu tư công, FDI)
        for t_idx, track in enumerate(FOCUS_TRACKS, 1):
            track_indices = _select_focus_indices(deduped_articles, track)
            if not track_indices:
                continue

            def _focus_builder(sum_len, char_cap, _indices=track_indices, _track=track):
                lines_text, used_ids = _format_lines_from_indices(
                    deduped_articles, _indices, summary_max_len=sum_len, max_chars=char_cap
                )
                prompt = (
                    f"Phân tích CHUYÊN SÂU mảng '{_track['title']}' tập trung vào: {_track['focus_hint']}.\n"
                    "Chấm điểm từng bài đáng chú ý theo thang 0-10 (học từ rubric tài chính):\n"
                    "- 9-10: Tác động hệ thống (chính sách tiền tệ/tài khóa, nghị định mới, số liệu ĐTC/FDI toàn quốc).\n"
                    "- 7-8: Quan trọng (dự án hạ tầng/FDI lớn, điều chỉnh lãi suất/tín dụng diện rộng, thương vụ lớn).\n"
                    "- 5-6: Hữu ích (diễn biến cụ thể của doanh nghiệp/địa phương có số liệu rõ).\n"
                    "- 0-4: Nhiễu / tin PR / khuyến mãi / biến động lặt vặt -> LOẠI BỎ khỏi featured_items.\n"
                    "Trả về DUY NHẤT JSON đúng cấu trúc:\n"
                    "{\n"
                    '  "overview": "3-4 câu tổng quan chi tiết bám sát số liệu/dự án thực tế trong danh sách",\n'
                    '  "key_metrics": ["số liệu/sự kiện nổi bật 1", "số liệu/sự kiện nổi bật 2", "số liệu/sự kiện nổi bật 3"],\n'
                    '  "trend_impact": "2 câu phân tích xu hướng và tác động tới dòng vốn, thị trường hoặc doanh nghiệp",\n'
                    '  "watchlist": "1-2 câu nêu rõ tín hiệu hoặc mốc cần theo dõi tiếp",\n'
                    '  "featured_items": [{"id": 0, "score": 9}, {"id": 1, "score": 8}, {"id": 2, "score": 7}]\n'
                    "}\n"
                    "Lưu ý: chỉ giữ 2-4 bài có score >= 5 trong featured_items, dùng đúng số nguyên id trong ngoặc vuông [].\n\n"
                    + lines_text
                )
                return prompt, f"{len(used_ids)} bài trọng tâm"

            try:
                f_parsed = _call_local_json_safe(
                    base_url, api_key, model_name, system_instruction,
                    _focus_builder,
                    budgets=[(150, 3400), (80, 2200)],
                    timeout_sec=min(timeout_sec, 180),
                    max_tokens=800,
                    enable_thinking=enable_thinking,
                    log_prefix=f"[Trọng tâm {t_idx}/3] {track['title']}",
                )
                scored_candidates = []
                seen_f = set()
                dropped_noise = 0
                raw_items = f_parsed.get("featured_items") or []
                for it in raw_items:
                    if not isinstance(it, dict):
                        continue
                    raw_id = it.get("id")
                    if isinstance(raw_id, str) and raw_id.strip().isdigit():
                        raw_id = int(raw_id.strip())
                    if not (isinstance(raw_id, int) and 0 <= raw_id < len(deduped_articles)) or raw_id in seen_f:
                        continue
                    seen_f.add(raw_id)
                    score = _normalize_score(it.get("score"))
                    if score is not None and score <= 4:
                        dropped_noise += 1
                    scored_candidates.append((raw_id, score))

                # Tương thích ngược nếu model trả featured_ids dạng mảng số nguyên
                if not scored_candidates:
                    for raw_id in f_parsed.get("featured_ids") or []:
                        if isinstance(raw_id, str) and raw_id.strip().isdigit():
                            raw_id = int(raw_id.strip())
                        if isinstance(raw_id, int) and 0 <= raw_id < len(deduped_articles) and raw_id not in seen_f:
                            seen_f.add(raw_id)
                            scored_candidates.append((raw_id, None))

                # Ưu tiên giữ bài score >= 5 (loại tin nhiễu/PR <= 4); sắp xếp giảm dần theo điểm
                kept_candidates = [c for c in scored_candidates if c[1] is None or c[1] >= 5]
                if not kept_candidates and scored_candidates:
                    # Nếu model chấm tất cả <= 4 thì vẫn giữ bài cao điểm nhất để không trống khung
                    scored_candidates.sort(key=lambda x: x[1] if x[1] is not None else -1, reverse=True)
                    kept_candidates = scored_candidates[:2]
                else:
                    kept_candidates.sort(key=lambda x: x[1] if x[1] is not None else 5, reverse=True)

                if dropped_noise > 0:
                    print(f"    -> Đã lọc {dropped_noise} tin điểm thấp (≤4/10, nhiễu/PR) khỏi mục '{track['title']}'.")

                feat_articles = []
                for raw_id, score in kept_candidates[:3]:
                    brief = _map_article_brief(deduped_articles[raw_id])
                    if score is not None:
                        brief["score"] = score
                    feat_articles.append(brief)
                    if raw_id not in candidate_id_set:
                        candidate_id_set.add(raw_id)
                        candidate_ids.append(raw_id)

                # Nếu model không trả bài hợp lệ, tự lấy 2 bài đầu của track làm ứng viên
                if not feat_articles:
                    for fallback_id in track_indices[:2]:
                        feat_articles.append(_map_article_brief(deduped_articles[fallback_id]))
                        if fallback_id not in candidate_id_set:
                            candidate_id_set.add(fallback_id)
                            candidate_ids.append(fallback_id)

                overview_txt = (f_parsed.get("overview") or "").strip()
                trend_txt = (f_parsed.get("trend_impact") or "").strip()
                watch_txt = (f_parsed.get("watchlist") or "").strip()
                metrics_list = [
                    str(m).strip() for m in (f_parsed.get("key_metrics") or [])
                    if str(m).strip()
                ][:4]

                if overview_txt or metrics_list:
                    focus_deep_dives.append({
                        "key": track["key"],
                        "title": track["title"],
                        "icon": track["icon"],
                        "primary_category": track["primary_category"],
                        "article_count": len(track_indices),
                        "overview": overview_txt,
                        "key_metrics": metrics_list,
                        "trend_impact": trend_txt,
                        "watchlist": watch_txt,
                        "featured_articles": feat_articles[:3],
                    })

                    # Đồng bộ nhận định ngắn vào trụ cột tương ứng của Dashboard
                    p_cat = track["primary_category"]
                    short_combined = " ".join(x for x in (overview_txt, watch_txt) if x)
                    if p_cat not in sector_insights_map and short_combined:
                        sector_insights_map[p_cat] = short_combined
                    elif p_cat in sector_insights_map and track["key"] == "fdi" and overview_txt:
                        # Ghép ngắn gọn góc nhìn FDI vào trụ cột Vĩ mô & Đầu tư
                        first_sent = overview_txt.split(".")[0].strip()
                        if first_sent:
                            sector_insights_map[p_cat] = f"{sector_insights_map[p_cat]} FDI: {first_sent}."
            except Exception as f_err:
                print(f"[!] Bỏ qua phân tích trọng tâm '{track['title']}' ({type(f_err).__name__}: {f_err}).")

        # Giai đoạn 2: Phân tích tuần tự các trụ cột bổ trợ còn lại có bài viết
        covered_primary = {t["primary_category"] for t in FOCUS_TRACKS}
        other_cats = [
            cat for cat in category_list
            if cat not in covered_primary and any(a.get("std_category") == cat for a in deduped_articles)
        ]
        if other_cats:
            print(f"[*] [Bổ trợ] Đang phân tích tuần tự {len(other_cats)} nhóm ngành còn lại...")
        for cat in other_cats:
            cat_indices = [i for i, a in enumerate(deduped_articles) if a.get("std_category") == cat][:8]
            if cat_indices and cat_indices[0] not in candidate_id_set:
                candidate_id_set.add(cat_indices[0])
                candidate_ids.append(cat_indices[0])

            def _cat_builder(sum_len, char_cap, _indices=cat_indices, _cat=cat):
                lines_text, used_ids = _format_lines_from_indices(
                    deduped_articles, _indices, summary_max_len=sum_len, max_chars=char_cap
                )
                prompt = (
                    f"Phân tích nhóm ngành '{_cat}' dựa trên tin 24h sau, trả về DUY NHẤT JSON:\n"
                    '{"insight":"2-3 câu rõ ràng: diễn biến chính có số liệu nếu có và điểm đáng chú ý."}\n\n'
                    + lines_text
                )
                return prompt, f"{len(used_ids)} bài"

            try:
                c_parsed = _call_local_json_safe(
                    base_url, api_key, model_name, system_instruction,
                    _cat_builder,
                    budgets=[(120, 2600), (60, 1600)],
                    timeout_sec=min(timeout_sec, 120),
                    max_tokens=360,
                    enable_thinking=enable_thinking,
                    log_prefix=f"[Ngành] {cat}",
                )
                insight_text = (c_parsed.get("insight") or "").strip()
                if insight_text:
                    sector_insights_map[cat] = insight_text
            except Exception as c_err:
                print(f"[!] Bỏ qua nhận định ngành '{cat}' ({type(c_err).__name__}: {c_err}).")

        # Bổ sung thêm ứng viên tin nếu chưa đủ 12 bài
        if len(candidate_ids) < 12:
            for idx in _select_representative_indices(deduped_articles, category_list, 16):
                if idx not in candidate_id_set:
                    candidate_id_set.add(idx)
                    candidate_ids.append(idx)
                if len(candidate_ids) >= 14:
                    break

        # Giai đoạn 3 (Reduce): Tách làm 2 lượt nhỏ độc lập để tránh tràn/cắt cụt JSON trên model 4B
        brief_lines = []
        for fd in focus_deep_dives:
            metrics_str = "; ".join(fd["key_metrics"][:2])
            brief_lines.append(
                f"* {fd['title']}: {fd['overview']}"
                + (f" Số liệu: {metrics_str}." if metrics_str else "")
            )
        for cat in other_cats:
            if cat in sector_insights_map:
                brief_lines.append(f"* {cat}: {sector_insights_map[cat]}")
        synthesized_context = "\n".join(brief_lines)

        final_parsed = {}

        # Lượt 3A: Bản tin Điều hành, Tâm lý, Cơ hội/Rủi ro, Chủ đề nóng & Đối chiếu lịch sử 3-5 ngày
        history_text, history_days_cnt = _load_recent_history_context(
            history_dir=history_dir,
            current_date_str=current_date_str,
            max_days=5,
            max_chars=900,
        )
        if history_days_cnt > 0:
            print(f"[*] Đã nạp bối cảnh {history_days_cnt} ngày gần nhất từ archive/manifest.json để đối chiếu.")

        def _exec_builder(ctx_cap):
            ctx_trim = synthesized_context[:ctx_cap]
            history_block = (
                "\n\nDIỄN BIẾN 3-5 NGÀY GẦN ĐÂY (để đối chiếu xu hướng):\n" + history_text
                if history_text else ""
            )
            trend_field = (
                '  "trend_vs_history": ["2-3 gạch đầu dòng ngắn nêu xu hướng tiếp diễn/tăng tốc hoặc điểm mới/đảo chiều so với những ngày qua"],\n'
                if history_text else ""
            )
            prompt = (
                "Dựa trên tổng hợp các mảng dưới đây, hãy viết BẢN TIN ĐIỀU HÀNH "
                "(ưu tiên trọng tâm Tài chính – Ngân hàng, Đầu tư Công và FDI). "
                "Trả về DUY NHẤT 1 JSON hợp lệ (không dùng dấu ngoặc kép \" bên trong nội dung câu):\n"
                "{\n"
                '  "market_sentiment": {"label": "Tích cực hoặc Trung tính hoặc Thận trọng", "reason": "1 câu lý giải"},\n'
                '  "executive_summary": "4 câu tổng hợp logic bức tranh tài chính - ngân hàng - ĐTC - FDI 24h qua",\n'
                + trend_field +
                '  "key_takeaways": ["điểm nhấn 1", "điểm nhấn 2", "điểm nhấn 3", "điểm nhấn 4"],\n'
                '  "opportunities": ["động lực/cơ hội 1", "động lực/cơ hội 2", "động lực/cơ hội 3"],\n'
                '  "risks": ["rủi ro/lưu ý 1", "rủi ro/lưu ý 2", "rủi ro/lưu ý 3"],\n'
                '  "hot_topics": ["chủ đề 1", "chủ đề 2", "chủ đề 3", "chủ đề 4", "chủ đề 5"]\n'
                "}\n\n"
                "TÓM LƯỢC CÁC MẢNG HÔM NAY:\n"
                + ctx_trim
                + history_block
            )
            label_info = f"{len(brief_lines)} mảng" + (f" + {history_days_cnt} ngày cũ" if history_days_cnt else "")
            return prompt, label_info

        try:
            exec_parsed = _call_local_json_safe(
                base_url, api_key, model_name, system_instruction,
                _exec_builder,
                budgets=[(2400,), (1600,)],
                timeout_sec=timeout_sec,
                max_tokens=960,
                enable_thinking=enable_thinking,
                log_prefix="[Tổng hợp 1/2] Bản tin Điều hành, Tâm lý & Cơ hội/Rủi ro",
            )
            final_parsed.update(exec_parsed)
        except Exception as exec_err:
            print(f"[!] Lượt tổng hợp Điều hành lỗi ({type(exec_err).__name__}: {exec_err}) -> Ghép tóm tắt từ 3 mảng trọng tâm.")
            final_parsed["executive_summary"] = " ".join(fd["overview"] for fd in focus_deep_dives if fd.get("overview"))
            final_parsed["key_takeaways"] = [m for fd in focus_deep_dives for m in fd.get("key_metrics", [])[:2]][:5]

        # Lượt 3B: Chốt Top 6 tin quan trọng nhất kèm nhãn tác động & nhóm chịu ảnh hưởng
        def _top_builder(sum_len, cand_cap):
            cand_text, used_cands = _format_lines_from_indices(
                deduped_articles, candidate_ids, summary_max_len=sum_len, max_chars=cand_cap
            )
            prompt = (
                "Chọn 6 tin quan trọng nhất từ danh sách sau (ưu tiên Tài chính – Ngân hàng, Đầu tư Công và FDI). "
                "Trả về DUY NHẤT 1 JSON hợp lệ (không dùng dấu ngoặc kép \" bên trong câu):\n"
                '{"top_stories": [{"id": 0, "impact": "Tích cực|Tiêu cực|Trung tính", "affected_sectors": "Ngân hàng, Đầu tư công", "reason": "1-2 câu ngắn nêu diễn biến và hàm ý"}]}\n'
                "Dùng đúng id số nguyên trong ngoặc vuông [].\n\n"
                + cand_text
            )
            return prompt, f"{len(used_cands)} tin ứng viên"

        try:
            top_parsed = _call_local_json_safe(
                base_url, api_key, model_name, system_instruction,
                _top_builder,
                budgets=[(100, 2600), (0, 1600)],
                timeout_sec=timeout_sec,
                max_tokens=896,
                enable_thinking=enable_thinking,
                log_prefix="[Tổng hợp 2/2] Chốt Top 6 tin trọng tâm 24h",
            )
            if top_parsed.get("top_stories"):
                final_parsed["top_stories"] = top_parsed["top_stories"]
        except Exception as top_err:
            print(f"[!] Lượt chốt Top tin lỗi ({type(top_err).__name__}: {top_err}) -> Dùng danh sách tin đề cử trọng tâm.")
            final_parsed["top_stories"] = [
                {"id": cid, "reason": "Tin trọng tâm được chọn lọc từ các mảng ưu tiên."}
                for cid in candidate_ids[:6]
            ]

        final_parsed["sector_insights"] = [
            {"category": c, "insight": txt} for c, txt in sector_insights_map.items()
        ]

        badge_label = "local-deep" if not enable_thinking else "local-deep-think"
        ai_analysis = _format_ai_analysis_result(
            parsed=final_parsed,
            deduped_articles=deduped_articles,
            category_list=category_list,
            original_count=original_count,
            local_dups_removed=local_dups_removed,
            chosen_model=model_name,
            chosen_thinking=badge_label,
            transport="local-ai",
            focus_deep_dives=focus_deep_dives,
        )
        print(
            f"[✓] Local AI ({model_name}, mode=deep) hoàn tất: "
            f"{len(focus_deep_dives)} mảng trọng tâm (Ngân hàng/ĐTC/FDI), "
            f"{len(ai_analysis['top_stories'])} tin trọng tâm, "
            f"{len(ai_analysis['sector_insights'])} nhận định ngành "
            f"(đã lọc {local_dups_removed} tin trùng bằng Python)."
        )
        return ai_analysis
    except Exception as e:
        print(f"[!] Local AI gặp lỗi ({type(e).__name__}: {e}).")
        return None


def analyze_articles_with_gemini(
    articles,
    categories,
    thinking_level=None,
    model=None,
    timeout_sec=DEFAULT_TIMEOUT_SEC,
    history_dir=None,
    current_date_str=None,
):
    """
    1. Lọc tin trùng tiêu đề bằng Python thuần (~0.05s, 0 token).
    2. Ưu tiên gọi Local AI (Galaxy Fold 5 LiteRT-LM OpenAI-compatible Server) nếu đã cấu hình
       `LOCAL_AI_BASE_URL` (hoặc `OPENAI_API_BASE`). Mặc định KHÔNG gọi Gemini API nếu đã bật Local AI.
    3. Nếu chưa cấu hình Local AI (hoặc bật `LOCAL_AI_FALLBACK_TO_GEMINI=true` khi Local AI lỗi):
       gọi Gemini API (`gemini-4-hydrogen` / `gemini-3.1-flash-lite`...).
    4. Fallback an toàn về Dashboard tiêu chuẩn nếu không có backend AI nào sẵn sàng.
    """
    if not articles:
        return articles, None

    load_dotenv_file()

    # Bước 1: Python tự lọc tin trùng trước (nhanh, chính xác, 0 token)
    original_count = len(articles)
    deduped_articles, local_dups_removed = deduplicate_articles_local(articles)
    if local_dups_removed > 0:
        print(f"[✓] Python đã tự lọc {local_dups_removed} tin trùng tiêu đề ({original_count} -> {len(deduped_articles)} bài).")

    category_list = list(categories)

    # Bước 2: Ưu tiên Local AI (Galaxy Fold 5) nếu đã cấu hình
    local_ai_url = (os.environ.get("LOCAL_AI_BASE_URL") or os.environ.get("OPENAI_API_BASE") or "").strip()
    local_ai_enabled_flag = os.environ.get("LOCAL_AI_ENABLED", "auto").strip().lower()
    use_local_ai = bool(local_ai_url) and local_ai_enabled_flag not in ("0", "false", "no")

    if use_local_ai:
        local_result = _try_local_ai(
            deduped_articles,
            category_list,
            original_count,
            local_dups_removed,
            history_dir=history_dir,
            current_date_str=current_date_str,
        )
        if local_result is not None:
            return deduped_articles, local_result

        allow_gemini_fallback = os.environ.get("LOCAL_AI_FALLBACK_TO_GEMINI", "false").strip().lower() in ("1", "true", "yes")
        if not allow_gemini_fallback:
            print("[*] Đã tắt fallback sang Gemini API (LOCAL_AI_FALLBACK_TO_GEMINI=false) -> Xuất Dashboard chế độ tiêu chuẩn.")
            return deduped_articles, None
        print("[*] Local AI không sẵn sàng -> Thử fallback sang Gemini API...")

    # Bước 3: Gemini API (khi chưa dùng Local AI hoặc bật fallback)
    api_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        print("[*] Không tìm thấy GEMINI_API_KEY -> Bỏ qua bước phân tích AI, xuất Dashboard chế độ tiêu chuẩn.")
        return deduped_articles, None

    chosen_model = (model or os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL).strip()
    fallback_model = (os.environ.get("GEMINI_FALLBACK_MODEL") or FALLBACK_MODEL).strip()
    chosen_thinking = (thinking_level or os.environ.get("GEMINI_THINKING_LEVEL") or DEFAULT_THINKING_LEVEL).strip().lower()
    if chosen_thinking not in VALID_THINKING_LEVELS:
        chosen_thinking = DEFAULT_THINKING_LEVEL

    transport = _select_transport()
    compact_articles = _build_lightweight_headlines_payload(deduped_articles, category_list)
    print(f"[*] Đang tóm tắt {len(compact_articles)}/{len(deduped_articles)} tiêu đề nổi bật bằng {chosen_model} "
          f"(thinking_level={chosen_thinking}, mode={transport}, timeout={timeout_sec}s)...")

    schema = _build_response_schema(category_list)

    system_instruction = (
        "Bạn là biên tập viên cao cấp phụ trách bản tin kinh tế - tài chính - chứng khoán - đầu tư Việt Nam. "
        "Chỉ dựa trên danh sách tiêu đề được cung cấp, KHÔNG bịa số liệu hay sự kiện ngoài danh sách. "
        "Viết tiếng Việt súc tích, khách quan, đi thẳng vào trọng tâm cho nhà đầu tư và lãnh đạo doanh nghiệp."
    )

    user_prompt = (
        "Dựa trên danh sách tiêu đề tin tức 24 giờ qua (CF=CafeF, BDT=Báo Đầu Tư), hãy trả về JSON ngắn gọn:\n"
        "1. `executive_summary`: 3-4 câu tổng quan diễn biến kinh tế - tài chính - đầu tư nổi bật.\n"
        "2. `key_takeaways`: 3-5 gạch đầu dòng điểm nhấn chính (mỗi ý 1 câu ngắn).\n"
        "3. `top_stories`: chọn 5-8 tin quan trọng nhất theo `id` gốc kèm `reason` (1 câu ngắn vì sao đáng chú ý).\n"
        "4. `sector_insights`: nhận định 1 câu thực tế cho mỗi trụ cột có tin nổi bật.\n\n"
        "Danh sách tiêu đề (JSON):\n"
        + json.dumps(compact_articles, ensure_ascii=False)
    )

    raw_text = ""
    active_model = chosen_model
    active_thinking = chosen_thinking
    last_err = None

    try:
        total_attempts = 1 + len(RETRY_DELAYS_SEC)
        for attempt in range(1, total_attempts + 1):
            try:
                raw_text = _invoke_once(
                    transport, api_key, active_model, active_thinking,
                    system_instruction, user_prompt, schema, timeout_sec
                )
                if raw_text:
                    break
            except Exception as err:
                last_err = err
                err_msg = f"{type(err).__name__}: {err}"
                if "timeout" in err_msg.lower() or "timed out" in err_msg.lower():
                    active_thinking = "low"
                if attempt < total_attempts and _is_retryable_error(err):
                    delay = RETRY_DELAYS_SEC[attempt - 1]
                    print(
                        f"[!] {active_model} gặp lỗi tạm thời (lần {attempt}/{total_attempts}: {err_msg}) "
                        f"-> Đợi {delay}s rồi thử lại (thinking_level={active_thinking})..."
                    )
                    time.sleep(delay)
                elif transport == "sdk" and not _is_retryable_error(err):
                    print(f"[!] Lỗi SDK ({err_msg}) -> Thử fallback sang REST API...")
                    transport = "rest-fallback"
                    raw_text = _invoke_once(
                        "rest", api_key, active_model, active_thinking,
                        system_instruction, user_prompt, schema, timeout_sec
                    )
                    break
                else:
                    print(f"[!] {active_model} thất bại sau {attempt} lần thử ({err_msg}).")
                    break

        # Nếu model chính vẫn quá tải 503/429/timeout -> chuyển sang model dự phòng (gemini-3.5-flash-lite)
        if not raw_text and fallback_model and fallback_model != chosen_model and last_err and _is_retryable_error(last_err):
            print(f"[*] Tự động chuyển sang model dự phòng '{fallback_model}' (thinking_level=low)...")
            active_model = fallback_model
            active_thinking = "low"
            raw_text = _invoke_once(
                transport if transport in ("sdk", "rest") else "rest",
                api_key, active_model, active_thinking,
                system_instruction, user_prompt, schema, timeout_sec
            )

        if not raw_text:
            raise last_err if last_err else ValueError("Phản hồi từ Gemini trống.")

        parsed = json.loads(_strip_json_fences(raw_text))
        if not isinstance(parsed, dict):
            raise ValueError("Dữ liệu JSON từ Gemini không phải object.")

        chosen_model = active_model
        chosen_thinking = active_thinking

    except Exception as e:
        print(f"[!] Phân tích Gemini gặp lỗi ({type(e).__name__}: {e}) -> Fallback về Dashboard tiêu chuẩn.")
        return deduped_articles, None

    # Ánh xạ Top tin quan trọng nhất về đúng bài & link gốc
    top_stories = []
    seen_top_ids = set()
    for item in parsed.get("top_stories") or []:
        if not isinstance(item, dict):
            continue
        idx = item.get("id")
        reason = (item.get("reason") or "").strip()
        if isinstance(idx, int) and 0 <= idx < len(deduped_articles) and idx not in seen_top_ids:
            seen_top_ids.add(idx)
            art = deduped_articles[idx]
            pub_val = art.get("pub_date")
            if isinstance(pub_val, datetime):
                pub_str = pub_val.strftime("%H:%M • %d/%m")
            elif pub_val:
                pub_str = str(pub_val)[:16]
            else:
                pub_str = ""
            top_stories.append({
                "title": art.get("title", ""),
                "url": art.get("url", "#"),
                "source": art.get("source", ""),
                "std_category": art.get("std_category", ""),
                "pub_date_str": pub_str,
                "reason": reason,
            })

    # Ánh xạ nhận định theo nhóm ngành
    valid_cats = set(category_list)
    sector_insights = {}
    for item in parsed.get("sector_insights") or []:
        if not isinstance(item, dict):
            continue
        cat = item.get("category")
        insight = (item.get("insight") or "").strip()
        if cat in valid_cats and insight:
            sector_insights[cat] = insight

    executive_summary = (parsed.get("executive_summary") or "").strip()
    key_takeaways = [
        str(k).strip() for k in (parsed.get("key_takeaways") or [])
        if str(k).strip()
    ]

    ai_analysis = {
        "model": chosen_model,
        "thinking_level": chosen_thinking,
        "transport": transport,
        "original_count": original_count,
        "duplicates_removed": local_dups_removed,
        "categories_refined": 0,
        "executive_summary": executive_summary,
        "key_takeaways": key_takeaways,
        "top_stories": top_stories,
        "sector_insights": sector_insights,
    }

    print(
        f"[✓] Gemini ({chosen_model}) hoàn tất: chọn {len(top_stories)} tin trọng tâm, "
        f"{len(sector_insights)} nhận định nhóm ngành (đã lọc {local_dups_removed} tin trùng bằng Python)."
    )
    return deduped_articles, ai_analysis
