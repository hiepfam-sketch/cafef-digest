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
):
    """Gọi OpenAI-compatible POST /v1/chat/completions trên Fold 5 LiteRT-LM Server (thuần urllib)."""
    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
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


def _format_ai_analysis_result(
    parsed,
    deduped_articles,
    category_list,
    original_count,
    local_dups_removed,
    chosen_model,
    chosen_thinking,
    transport,
):
    """Ánh xạ JSON kết quả AI thành cấu trúc chuẩn dùng cho Dashboard HTML & Email."""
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

    return {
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


def _build_compact_text_lines(articles, categories, max_count=25, summary_max_len=80, max_chars=4200):
    """
    Tạo danh sách dạng dòng text siêu gọn (không lặp JSON key hay tên trụ cột dài)
    để luôn nằm an toàn dưới giới hạn 4096 tokens của mô hình local trên Fold 5.
    """
    selected_indices = _select_representative_indices(articles, categories, max_count)
    lines = []
    total_chars = 0
    used_count = 0
    for idx in selected_indices:
        art = articles[idx]
        src = "CF" if art.get("source") == "CafeF" else "BDT"
        title = (art.get("title") or "").strip()
        if len(title) > 110:
            title = title[:107].rstrip() + "..."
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
        used_count += 1
    return "\n".join(lines), used_count


def _build_rich_articles_payload(articles, categories, max_count=25, summary_max_len=80):
    """Giữ tương thích: trả về chuỗi text gọn cho prompt Local AI."""
    text, _ = _build_compact_text_lines(
        articles, categories, max_count=max_count, summary_max_len=summary_max_len
    )
    return text


def _is_context_too_long_error(err):
    """Phát hiện lỗi vượt quá giới hạn token đầu vào (4096 tokens) trên Fold 5."""
    msg = f"{type(err).__name__}: {err}".lower()
    return "too long" in msg or "maximum number of tokens" in msg or "context length" in msg


def _try_local_ai(deduped_articles, category_list, original_count, local_dups_removed):
    """
    Thử phân tích bằng Fold 5 Local AI (OpenAI-compatible, giới hạn ngữ cảnh 4096 tokens).
    Hỗ trợ 2 chế độ qua `LOCAL_AI_MODE`:
    - `full` (mặc định): dùng format dòng text siêu gọn (bỏ JSON key lặp lại) + chạy tuần tự 2 lượt:
      + Lượt 1: Tóm tắt điều hành + Điểm nhấn chính + Top 6 tin quan trọng nhất (~25 bài kèm tóm tắt ngắn).
      + Lượt 2: Nhận định chuyên sâu (2 câu) riêng cho từng trụ cột có tin (tối đa 6 bài/ngành).
    - `lite`: 1 lượt nhanh với ~20 tiêu đề ngắn.
    Trả về dict `ai_analysis` nếu thành công, hoặc `None` nếu lỗi / offline.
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
    local_mode = (os.environ.get("LOCAL_AI_MODE") or "full").strip().lower()
    if local_mode not in ("full", "lite"):
        local_mode = "full"

    default_max_art = 25 if local_mode == "full" else 20
    default_max_tok = 1024 if local_mode == "full" else 768

    try:
        max_articles = int(os.environ.get("LOCAL_AI_MAX_ARTICLES", default_max_art))
    except ValueError:
        max_articles = default_max_art
    # Đảm bảo không quá lớn so với context 4096 tokens của mô hình local trên Fold 5
    max_articles = max(10, min(max_articles, 35))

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
        "Bạn là biên tập viên tài chính Việt Nam. "
        "Chỉ trả về DUY NHẤT 1 JSON object hợp lệ, không thêm chữ ngoài JSON, không bịa số liệu."
    )

    def _build_pass1_prompt(n_articles, sum_len, char_cap):
        if local_mode == "full":
            lines_text, used = _build_compact_text_lines(
                deduped_articles, category_list,
                max_count=n_articles, summary_max_len=sum_len, max_chars=char_cap
            )
            prompt = (
                "Dựa vào tin 24h (CF=CafeF, BDT=Báo Đầu Tư), trả về JSON:\n"
                '{"executive_summary":"3-4 câu tổng quan có số liệu nổi bật",'
                '"key_takeaways":["ý 1","ý 2","ý 3","ý 4"],'
                '"top_stories":[{"id":0,"reason":"1 câu lý do"}]}\n'
                "Chọn 5-6 tin quan trọng nhất cho top_stories (dùng đúng id trong ngoặc vuông []).\n\n"
                + lines_text
            )
        else:
            lines_text, used = _build_compact_text_lines(
                deduped_articles, category_list,
                max_count=n_articles, summary_max_len=0, max_chars=char_cap
            )
            cats_text = "; ".join(category_list)
            prompt = (
                "Dựa vào tiêu đề 24h (CF=CafeF, BDT=Báo Đầu Tư), trả về JSON:\n"
                '{"executive_summary":"3 câu tổng quan",'
                '"key_takeaways":["ý 1","ý 2","ý 3"],'
                '"top_stories":[{"id":0,"reason":"1 câu lý do"}],'
                '"sector_insights":[{"category":"tên trụ cột","insight":"1 câu"}]}\n'
                f"Trụ cột: {cats_text}\n\n"
                + lines_text
            )
        return prompt, used

    try:
        # Thử lần 1 với ngân sách an toàn (< ~2600 tokens đầu vào), nếu vẫn quá 4096 thì tự nén đôi và thử lại
        raw_text = ""
        last_err = None
        budgets = [
            (max_articles, 80 if local_mode == "full" else 0, 4200),
            (max(10, max_articles // 2), 0, 2600),
        ]
        for attempt_idx, (n_art, sum_len, char_cap) in enumerate(budgets, 1):
            user_prompt, used_cnt = _build_pass1_prompt(n_art, sum_len, char_cap)
            label = "[Lượt 1/2] " if local_mode == "full" else ""
            print(
                f"[*] {label}Đang phân tích {used_cnt}/{len(deduped_articles)} bài (~{len(user_prompt)} ký tự) "
                f"bằng Local AI '{model_name}' (mode={local_mode}, enable_thinking={enable_thinking})..."
            )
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
                break
            except Exception as err:
                last_err = err
                if attempt_idx < len(budgets) and _is_context_too_long_error(err):
                    print("[!] Prompt vượt giới hạn 4096 tokens -> Tự động rút gọn còn một nửa và thử lại...")
                    continue
                raise

        if not raw_text:
            raise last_err if last_err else ValueError("Phản hồi từ Local AI trống.")
        cleaned = _strip_thinking_and_extract_json(raw_text)
        if not cleaned:
            raise ValueError("Phản hồi từ Local AI trống.")
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            raise ValueError("Dữ liệu JSON từ Local AI không phải object.")

        # Lượt 2 (chỉ chạy ở chế độ full): gọi tuần tự từng trụ cột để nhận định sâu, luôn gọn dưới 4096 tokens
        if local_mode == "full":
            sector_insights_list = []
            active_cats = [
                cat for cat in category_list
                if any(a.get("std_category") == cat for a in deduped_articles)
            ]
            print(f"[*] [Lượt 2/2] Đang viết nhận định chuyên sâu tuần tự cho {len(active_cats)} trụ cột...")
            for cat in active_cats:
                cat_articles = [a for a in deduped_articles if a.get("std_category") == cat][:6]
                cat_lines = []
                total_c = 0
                for a in cat_articles:
                    t = (a.get("title") or "").strip()
                    if len(t) > 100:
                        t = t[:97].rstrip() + "..."
                    s = (a.get("summary") or "").strip()
                    if len(s) > 80:
                        s = s[:77].rstrip() + "..."
                    line = f"- {t}" + (f" — {s}" if s else "")
                    if cat_lines and total_c + len(line) + 1 > 2200:
                        break
                    cat_lines.append(line)
                    total_c += len(line) + 1

                cat_prompt = (
                    f"Phân tích nhóm ngành '{cat}' từ các tin 24h sau, trả về DUY NHẤT JSON:\n"
                    '{"insight":"2 câu ngắn gọn: câu 1 diễn biến chính (có số liệu nếu có), câu 2 điểm cần theo dõi."}\n\n'
                    + "\n".join(cat_lines)
                )
                try:
                    cat_raw = _call_local_ai_chat(
                        base_url=base_url,
                        api_key=api_key,
                        model=model_name,
                        system_instruction=system_instruction,
                        user_prompt=cat_prompt,
                        timeout_sec=min(timeout_sec, 120),
                        max_tokens=320,
                        enable_thinking=enable_thinking,
                    )
                    cat_cleaned = _strip_thinking_and_extract_json(cat_raw)
                    cat_parsed = json.loads(cat_cleaned)
                    insight_text = (cat_parsed.get("insight") or "").strip() if isinstance(cat_parsed, dict) else ""
                    if insight_text:
                        sector_insights_list.append({"category": cat, "insight": insight_text})
                except Exception as cat_err:
                    print(f"[!] Bỏ qua nhận định ngành '{cat}' ({type(cat_err).__name__}: {cat_err}).")
            parsed["sector_insights"] = sector_insights_list

        badge_label = f"local-{local_mode}" if not enable_thinking else f"local-{local_mode}-think"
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
            f"[✓] Local AI ({model_name}, mode={local_mode}) hoàn tất: chọn {len(ai_analysis['top_stories'])} tin trọng tâm, "
            f"{len(ai_analysis['sector_insights'])} nhận định nhóm ngành (đã lọc {local_dups_removed} tin trùng bằng Python)."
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
        local_result = _try_local_ai(deduped_articles, category_list, original_count, local_dups_removed)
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
