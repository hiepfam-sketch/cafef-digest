#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Static Dashboard Publisher (GitHub Git Data API -> GitHub Pages / Render Static Site)
Đẩy đồng thời trong 1 commit duy nhất lên nhánh `publish`:
- `index.html` (bản tin mới nhất)
- `archive/YYYY-MM-DD.html` (bản lưu trữ theo ngày — tái sử dụng chung blob với `index.html`)
- `archive/manifest.json` (mục lục các ngày lưu trữ, tự động gộp với remote và dọn ngày quá hạn)

Sử dụng Python thuần (`urllib.request`, không cần cài git trong Docker).
"""

import os
import re
import json
import base64
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta

VN_TZ = timezone(timedelta(hours=7))
DEFAULT_REPO = "hiepfam-sketch/cafef-digest"
DEFAULT_BRANCH = "publish"
DEFAULT_TARGET_PATH = "index.html"
DEFAULT_ARCHIVE_RETENTION_DAYS = 365


def _github_api_request(url, token, method="GET", payload=None, timeout_sec=60):
    """Gọi GitHub REST API với token xác thực."""
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "cafef-digest-publisher/2.0",
    }
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


def _get_remote_manifest(repo, branch, token):
    """Đọc `archive/manifest.json` hiện có trên nhánh publish (trả về dict rỗng nếu chưa tồn tại)."""
    url = f"https://api.github.com/repos/{repo}/contents/archive/manifest.json?ref={branch}"
    try:
        info = _github_api_request(url, token, method="GET")
        content_b64 = info.get("content") or ""
        if content_b64:
            decoded = base64.b64decode(content_b64).decode("utf-8", errors="replace")
            data = json.loads(decoded)
            if isinstance(data, dict):
                return data
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {}
        raise
    except Exception:
        return {}
    return {}


def _resolve_retention_days(retention_days=None):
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


def _merge_manifests(remote_manifest, local_manifest, report_date, retention_days):
    """
    Gộp danh sách ngày từ remote và local để không bao giờ làm mất lịch sử đã lưu trên GitHub,
    đồng thời lọc các ngày cũ hơn `retention_days` (mặc định 365 ngày).
    Trả về `(merged_manifest_dict, expired_remote_paths)`.
    """
    days_by_date = {}
    remote_dates = set()

    for item in ((remote_manifest or {}).get("days") or []):
        d_key = str(item.get("date") or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d_key):
            days_by_date[d_key] = item
            remote_dates.add(d_key)

    for item in ((local_manifest or {}).get("days") or []):
        d_key = str(item.get("date") or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d_key):
            days_by_date[d_key] = item

    # Bảo đảm ngày hôm nay luôn có mặt trong manifest
    if report_date and report_date not in days_by_date:
        try:
            disp = datetime.strptime(report_date, "%Y-%m-%d").strftime("%d/%m/%Y")
        except ValueError:
            disp = report_date
        days_by_date[report_date] = {
            "date": report_date,
            "display_date": disp,
            "file": f"archive/{report_date}.html",
        }

    cutoff_str = None
    if retention_days > 0 and report_date:
        try:
            ref_dt = datetime.strptime(report_date, "%Y-%m-%d")
            cutoff_str = (ref_dt - timedelta(days=retention_days)).strftime("%Y-%m-%d")
        except ValueError:
            cutoff_str = None

    kept_days = []
    expired_remote_paths = []
    for d_key in sorted(days_by_date.keys(), reverse=True):
        if cutoff_str and d_key < cutoff_str:
            if d_key in remote_dates:
                expired_remote_paths.append(f"archive/{d_key}.html")
            continue
        kept_days.append(days_by_date[d_key])

    updated_at = (
        (local_manifest or {}).get("updated_at")
        or datetime.now(VN_TZ).isoformat()
    )
    merged = {
        "updated_at": updated_at,
        "latest_date": kept_days[0]["date"] if kept_days else report_date,
        "retention_days": retention_days,
        "days": kept_days,
    }
    return merged, expired_remote_paths


def _create_blob(repo, token, raw_bytes):
    """Tạo Git blob từ dữ liệu nhị phân (base64) và trả về SHA."""
    url = f"https://api.github.com/repos/{repo}/git/blobs"
    payload = {
        "content": base64.b64encode(raw_bytes).decode("ascii"),
        "encoding": "base64",
    }
    res = _github_api_request(url, token, method="POST", payload=payload)
    return res["sha"]


def publish_dashboard_to_github(
    html_file_path,
    repo=None,
    branch=None,
    target_path=DEFAULT_TARGET_PATH,
    token=None,
    archive_dir=None,
    report_date=None,
    retention_days=None,
):
    """
    Đẩy đồng thời `index.html`, `archive/YYYY-MM-DD.html` và `archive/manifest.json`
    lên nhánh `publish` trong **1 commit duy nhất** bằng GitHub Git Data API.

    Trả về True nếu thành công, False nếu thiếu token hoặc gặp lỗi (không làm crash pipeline).
    """
    auth_token = (
        token
        or os.environ.get("PUBLISH_GITHUB_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or ""
    ).strip()

    if not auth_token:
        print("[*] Không tìm thấy PUBLISH_GITHUB_TOKEN -> Bỏ qua bước đẩy website tĩnh lên GitHub.")
        return False

    if not html_file_path or not os.path.isfile(html_file_path):
        print(f"[!] Không tìm thấy tệp Dashboard để xuất bản: {html_file_path}")
        return False

    target_repo = (repo or os.environ.get("PUBLISH_GITHUB_REPO") or DEFAULT_REPO).strip()
    target_branch = (branch or os.environ.get("PUBLISH_GITHUB_BRANCH") or DEFAULT_BRANCH).strip()
    keep_days = _resolve_retention_days(retention_days)

    now_vn = datetime.now(VN_TZ)
    date_str = (report_date or now_vn.strftime("%Y-%m-%d")).strip()
    local_archive_dir = archive_dir or os.path.join(
        os.path.dirname(os.path.abspath(html_file_path)), "archive"
    )
    local_manifest_path = os.path.join(local_archive_dir, "manifest.json")

    local_manifest = {}
    if os.path.isfile(local_manifest_path):
        try:
            with open(local_manifest_path, "r", encoding="utf-8") as f:
                local_manifest = json.load(f)
        except Exception:
            local_manifest = {}

    try:
        with open(html_file_path, "rb") as f:
            html_bytes = f.read()

        # 1. Lấy commit hiện tại và base_tree của nhánh publish
        ref_url = f"https://api.github.com/repos/{target_repo}/git/ref/heads/{target_branch}"
        ref_data = _github_api_request(ref_url, auth_token, method="GET")
        parent_commit_sha = ref_data["object"]["sha"]

        commit_url = f"https://api.github.com/repos/{target_repo}/git/commits/{parent_commit_sha}"
        parent_commit = _github_api_request(commit_url, auth_token, method="GET")
        base_tree_sha = parent_commit["tree"]["sha"]

        # 2. Gộp manifest từ remote + local để bảo toàn toàn bộ lịch sử
        remote_manifest = _get_remote_manifest(target_repo, target_branch, auth_token)
        merged_manifest, expired_remote_paths = _merge_manifests(
            remote_manifest=remote_manifest,
            local_manifest=local_manifest,
            report_date=date_str,
            retention_days=keep_days,
        )
        manifest_bytes = json.dumps(merged_manifest, ensure_ascii=False, indent=2).encode("utf-8")

        # 3. Tạo blob (tái sử dụng chung 1 blob HTML cho cả index.html và archive/YYYY-MM-DD.html)
        html_blob_sha = _create_blob(target_repo, auth_token, html_bytes)
        manifest_blob_sha = _create_blob(target_repo, auth_token, manifest_bytes)

        # 4. Tạo Git tree mới (gồm index.html, archive/YYYY-MM-DD.html, archive/manifest.json và xóa file quá hạn)
        tree_entries = [
            {
                "path": target_path,
                "mode": "100644",
                "type": "blob",
                "sha": html_blob_sha,
            },
            {
                "path": f"archive/{date_str}.html",
                "mode": "100644",
                "type": "blob",
                "sha": html_blob_sha,
            },
            {
                "path": "archive/manifest.json",
                "mode": "100644",
                "type": "blob",
                "sha": manifest_blob_sha,
            },
        ]
        for expired_path in expired_remote_paths:
            tree_entries.append({
                "path": expired_path,
                "mode": "100644",
                "type": "blob",
                "sha": None,
            })

        trees_url = f"https://api.github.com/repos/{target_repo}/git/trees"
        new_tree = _github_api_request(
            trees_url,
            auth_token,
            method="POST",
            payload={"base_tree": base_tree_sha, "tree": tree_entries},
        )
        new_tree_sha = new_tree["sha"]

        # 5. Tạo commit mới & cập nhật ref nhánh publish
        now_str = now_vn.strftime("%Y-%m-%d %H:%M (VN)")
        days_count = len(merged_manifest.get("days") or [])
        commit_msg = f"Cập nhật Dashboard {now_str} (lưu trữ {days_count} ngày)"

        commits_url = f"https://api.github.com/repos/{target_repo}/git/commits"
        new_commit = _github_api_request(
            commits_url,
            auth_token,
            method="POST",
            payload={
                "message": commit_msg,
                "tree": new_tree_sha,
                "parents": [parent_commit_sha],
            },
        )
        new_commit_sha = new_commit["sha"]

        patch_ref_url = f"https://api.github.com/repos/{target_repo}/git/refs/heads/{target_branch}"
        _github_api_request(
            patch_ref_url,
            auth_token,
            method="PATCH",
            payload={"sha": new_commit_sha, "force": False},
        )

        # Đồng bộ ngược manifest đã gộp về đĩa local (để T520 cũng thấy đủ lịch sử)
        if os.path.isdir(local_archive_dir):
            try:
                with open(local_manifest_path, "wb") as f:
                    f.write(manifest_bytes)
            except OSError:
                pass

        pruned_note = f", dọn {len(expired_remote_paths)} bản cũ" if expired_remote_paths else ""
        print(
            f"[✓] Đã xuất bản {target_path} + archive/{date_str}.html + archive/manifest.json "
            f"({days_count} ngày lưu trữ{pruned_note}) lên {target_repo}@{target_branch} "
            f"(commit {new_commit_sha[:7]}) -> GitHub Pages sẽ tự cập nhật sau vài giây."
        )
        return True
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        print(f"[!] Lỗi xuất bản lên GitHub (HTTP {e.code} {e.reason}): {err_body}")
        return False
    except Exception as e:
        print(f"[!] Lỗi xuất bản lên GitHub ({type(e).__name__}: {e})")
        return False
