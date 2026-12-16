#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gemini Analyzer for Financial & Investment Daily Digest (CafeF & Báo Đầu Tư)
Tích hợp mô hình gemini-4-hydrogen (Interactions API) với mức thinking_level
tùy chọn ("low" | "medium", mặc định "medium"):
- Python >= 3.10 có cài `google-genai`: dùng SDK `client.interactions.create`
- Python < 3.10 (Windows cũ) hoặc chưa cài SDK: tự động gọi REST API bằng `urllib.request`
- Fallback an toàn: thiếu GEMINI_API_KEY hoặc lỗi API sẽ trả về None để pipeline
  vẫn xuất Dashboard HTML bình thường không bị gián đoạn.
"""

import os
import sys
import json
import time
import urllib.request
import urllib.error
from datetime import datetime

DEFAULT_MODEL = "gemini-4-hydrogen"
FALLBACK_MODEL = "gemini-3.5-flash-lite"
DEFAULT_THINKING_LEVEL = "medium"
VALID_THINKING_LEVELS = ("low", "medium")
INTERACTIONS_REST_URL = "https://generativelanguage.googleapis.com/v1/interactions"

# Giới hạn số bài đưa vào prompt để giữ gọn token, phản hồi nhanh và nhẹ RAM (< 100 MB)
MAX_ARTICLES_FOR_AI = 120
DEFAULT_TIMEOUT_SEC = 300
RETRY_DELAYS_SEC = (10, 25)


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


def _build_response_schema(categories):
    """JSON Schema cho output có cấu trúc từ Gemini Interactions API."""
    return {
        "type": "object",
        "properties": {
            "executive_summary": {
                "type": "string",
                "description": "Đoạn tóm tắt điều hành súc tích (3-5 câu tiếng Việt) khái quát bức tranh kinh tế, tài chính, chứng khoán và đầu tư 24h qua."
            },
            "key_takeaways": {
                "type": "array",
                "items": {"type": "string"},
                "description": "3 đến 5 gạch đầu dòng điểm nhấn quan trọng nhất trong ngày, mỗi ý 1 câu ngắn gọn, có số liệu nếu bài gốc có."
            },
            "top_stories": {
                "type": "array",
                "description": "5 đến 8 tin tức quan trọng nhất đáng đọc nhất trong 24h qua, chọn theo id bài viết gốc.",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer", "description": "ID số nguyên của bài viết từ danh sách đầu vào."},
                        "reason": {"type": "string", "description": "Lý do ngắn gọn (1 câu) giải thích vì sao tin này quan trọng với nhà đầu tư / doanh nghiệp."}
                    },
                    "required": ["id", "reason"]
                }
            },
            "duplicate_ids": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "Danh sách ID các bài viết bị trùng lặp sự kiện giữa CafeF và Báo Đầu Tư (hoặc trùng trong cùng 1 báo). Chỉ liệt kê ID của bản trùng cần ẩn đi, luôn giữ lại 1 bản tốt/đầy đủ nhất."
            },
            "category_overrides": {
                "type": "array",
                "description": "Chỉ liệt kê các bài viết hiện đang bị phân loại sai trụ cột và cần chuyển sang đúng 1 trong 7 trụ cột chuẩn.",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "category": {
                            "type": "string",
                            "enum": list(categories)
                        }
                    },
                    "required": ["id", "category"]
                }
            },
            "sector_insights": {
                "type": "array",
                "description": "Nhận định ngắn (1-2 câu) cho từng nhóm ngành/trụ cột có bài viết nổi bật.",
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "enum": list(categories)
                        },
                        "insight": {
                            "type": "string",
                            "description": "Nhận định ngắn gọn (1-2 câu) phản ánh diễn biến thực tế trong 24h qua của nhóm ngành này."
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
            "duplicate_ids",
            "category_overrides",
            "sector_insights"
        ]
    }


def _select_balanced_indices(articles, max_count=MAX_ARTICLES_FOR_AI):
    """Chọn tối đa max_count bài mới nhất cân bằng giữa CafeF và Báo Đầu Tư, giữ nguyên index gốc."""
    if len(articles) <= max_count:
        return list(range(len(articles)))

    cafef_idx = [i for i, a in enumerate(articles) if a.get("source") == "CafeF"]
    bdt_idx = [i for i, a in enumerate(articles) if a.get("source") != "CafeF"]

    bdt_quota = min(len(bdt_idx), max(40, max_count // 3))
    cafef_quota = min(len(cafef_idx), max_count - bdt_quota)
    # Nếu CafeF ít hơn quota, bù thêm cho Báo Đầu Tư
    if cafef_quota + bdt_quota < max_count:
        bdt_quota = min(len(bdt_idx), max_count - cafef_quota)

    selected = sorted(cafef_idx[:cafef_quota] + bdt_idx[:bdt_quota])
    return selected


def _build_compact_articles_payload(articles):
    """Tạo danh sách gọn nhẹ để gửi Gemini, tiết kiệm token và rút ngắn thời gian phản hồi."""
    selected_indices = _select_balanced_indices(articles, MAX_ARTICLES_FOR_AI)
    compact = []
    for idx in selected_indices:
        art = articles[idx]
        pub_val = art.get("pub_date")
        if isinstance(pub_val, datetime):
            pub_str = pub_val.strftime("%H:%M %d/%m")
        elif pub_val:
            pub_str = str(pub_val)[:16]
        else:
            pub_str = ""

        summary = (art.get("summary") or "").strip()
        if len(summary) > 140:
            summary = summary[:137].rstrip() + "..."

        compact.append({
            "id": idx,
            "source": art.get("source", ""),
            "cat": art.get("std_category", ""),
            "time": pub_str,
            "title": (art.get("title") or "").strip(),
            "summary": summary
        })
    return compact


def _extract_text_from_rest_response(resp_json):
    """Trích xuất văn bản trả về từ JSON của Interactions REST API."""
    if not isinstance(resp_json, dict):
        return ""

    # Schema mới: steps[] -> type == "model_output" -> content[] -> type == "text"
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

    # Dự phòng nếu API trả về outputs[]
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
            "User-Agent": "cafef-digest/2.0",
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


def analyze_articles_with_gemini(
    articles,
    categories,
    thinking_level=None,
    model=None,
    timeout_sec=DEFAULT_TIMEOUT_SEC,
):
    """
    Phân tích danh sách bài viết bằng Gemini (`gemini-4-hydrogen`).

    Trả về tuple `(processed_articles, ai_analysis)`:
    - Nếu thành công: `processed_articles` đã được lọc trùng và chuẩn hóa 7 trụ cột;
      `ai_analysis` là dict chứa `executive_summary`, `key_takeaways`, `top_stories`
      (đã ánh xạ link gốc từ crawler), `sector_insights`, và metadata.
    - Nếu thiếu GEMINI_API_KEY hoặc có lỗi: trả về `(articles, None)` để fallback an toàn.
    """
    if not articles:
        return articles, None

    load_dotenv_file()

    api_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        print("[*] Không tìm thấy GEMINI_API_KEY -> Bỏ qua bước phân tích AI, xuất Dashboard chế độ tiêu chuẩn.")
        return articles, None

    chosen_model = (model or os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL).strip()
    fallback_model = (os.environ.get("GEMINI_FALLBACK_MODEL") or FALLBACK_MODEL).strip()
    chosen_thinking = (thinking_level or os.environ.get("GEMINI_THINKING_LEVEL") or DEFAULT_THINKING_LEVEL).strip().lower()
    if chosen_thinking not in VALID_THINKING_LEVELS:
        chosen_thinking = DEFAULT_THINKING_LEVEL

    transport = _select_transport()
    compact_articles = _build_compact_articles_payload(articles)
    print(f"[*] Đang phân tích {len(compact_articles)}/{len(articles)} bài viết bằng {chosen_model} "
          f"(thinking_level={chosen_thinking}, mode={transport}, timeout={timeout_sec}s)...")

    category_list = list(categories)
    schema = _build_response_schema(category_list)

    system_instruction = (
        "Bạn là biên tập viên cao cấp phụ trách bản tin kinh tế - tài chính - chứng khoán - đầu tư Việt Nam. "
        "Chỉ dựa trên danh sách tin tức được cung cấp, KHÔNG bịa số liệu hay sự kiện ngoài danh sách. "
        "Viết tiếng Việt chuẩn mực, súc tích, khách quan, đi thẳng vào trọng tâm cho nhà đầu tư và lãnh đạo doanh nghiệp."
    )

    user_prompt = (
        "Hãy phân tích danh sách tin tức 24 giờ qua từ CafeF và Báo Đầu Tư dưới đây và trả về JSON đúng schema:\n"
        "1. Lọc tin trùng (`duplicate_ids`): phát hiện các bài nói về CÙNG MỘT SỰ KIỆN giữa CafeF và Báo Đầu Tư "
        "(hoặc trùng lặp trong cùng báo). Chỉ đưa ID của bản trùng cần bỏ vào `duplicate_ids`, luôn giữ lại 1 bản rõ/đầy đủ nhất.\n"
        "2. Chuẩn hóa phân loại (`category_overrides`): chỉ liệt kê các bài hiện phân loại chưa đúng trụ cột, "
        "chuyển về đúng 1 trong 7 trụ cột sau:\n"
        + "\n".join(f"   - {c}" for c in category_list) + "\n"
        "3. Viết `executive_summary` (3-5 câu) và `key_takeaways` (3-5 ý ngắn gọn, súc tích).\n"
        "4. Chọn 5-8 tin quan trọng nhất (`top_stories`) theo `id` gốc kèm `reason` (1 câu ngắn). "
        "KHÔNG chọn các ID đã nằm trong `duplicate_ids`.\n"
        "5. Viết `sector_insights` (1-2 câu nhận định thực tế) cho từng trụ cột có tin nổi bật.\n\n"
        "Danh sách bài viết (JSON):\n"
        + json.dumps(compact_articles, ensure_ascii=False)
    )

    raw_text = ""
    active_model = chosen_model
    active_thinking = chosen_thinking
    last_err = None

    try:
        # 1. Thử trên model chính (có retry khi gặp 503/429/timeout)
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
                    # Lỗi SDK cục bộ không phải 503/429 -> thử fallback sang REST 1 lần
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

        # 2. Nếu model chính vẫn quá tải 503/429/timeout -> thử model dự phòng (gemini-3.5-flash-lite)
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
        return articles, None

    # 1. Áp dụng chuẩn hóa phân loại vào 7 trụ cột
    valid_cats = set(category_list)
    override_count = 0
    for ov in parsed.get("category_overrides") or []:
        if not isinstance(ov, dict):
            continue
        idx = ov.get("id")
        new_cat = ov.get("category")
        if isinstance(idx, int) and 0 <= idx < len(articles) and new_cat in valid_cats:
            if articles[idx].get("std_category") != new_cat:
                articles[idx]["std_category"] = new_cat
                override_count += 1

    # 2. Áp dụng lọc tin trùng (có ngưỡng an toàn tránh xóa quá 50% tổng số bài)
    raw_dup_ids = parsed.get("duplicate_ids") or []
    dup_id_set = {
        idx for idx in raw_dup_ids
        if isinstance(idx, int) and 0 <= idx < len(articles)
    }
    if len(dup_id_set) > len(articles) * 0.5:
        print(f"[!] Cảnh báo: Gemini đề xuất lọc {len(dup_id_set)}/{len(articles)} bài (>50%), bỏ qua lọc trùng để đảm bảo an toàn.")
        dup_id_set = set()

    # 3. Ánh xạ Top tin quan trọng nhất về đúng bài & link gốc
    top_stories = []
    seen_top_ids = set()
    for item in parsed.get("top_stories") or []:
        if not isinstance(item, dict):
            continue
        idx = item.get("id")
        reason = (item.get("reason") or "").strip()
        if isinstance(idx, int) and 0 <= idx < len(articles) and idx not in dup_id_set and idx not in seen_top_ids:
            seen_top_ids.add(idx)
            art = articles[idx]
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

    # 4. Ánh xạ nhận định theo nhóm ngành
    sector_insights = {}
    for item in parsed.get("sector_insights") or []:
        if not isinstance(item, dict):
            continue
        cat = item.get("category")
        insight = (item.get("insight") or "").strip()
        if cat in valid_cats and insight:
            sector_insights[cat] = insight

    # 5. Lọc danh sách bài viết sau khi bỏ tin trùng
    deduped_articles = [art for i, art in enumerate(articles) if i not in dup_id_set]

    executive_summary = (parsed.get("executive_summary") or "").strip()
    key_takeaways = [
        str(k).strip() for k in (parsed.get("key_takeaways") or [])
        if str(k).strip()
    ]

    ai_analysis = {
        "model": chosen_model,
        "thinking_level": chosen_thinking,
        "transport": transport,
        "original_count": len(articles),
        "duplicates_removed": len(dup_id_set),
        "categories_refined": override_count,
        "executive_summary": executive_summary,
        "key_takeaways": key_takeaways,
        "top_stories": top_stories,
        "sector_insights": sector_insights,
    }

    print(
        f"[✓] Gemini phân tích hoàn tất: lọc {len(dup_id_set)} tin trùng, "
        f"chuẩn hóa lại {override_count} phân loại, chọn {len(top_stories)} tin trọng tâm."
    )
    return deduped_articles, ai_analysis
