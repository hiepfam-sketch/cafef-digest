#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Static Dashboard Publisher (GitHub Contents API -> Render Static Site / GitHub Pages)
Đẩy duy nhất tệp `latest_dashboard.html` thành `index.html` trên nhánh `publish`
bằng Python thuần (`urllib.request`, không cần cài git trong Docker).
"""

import os
import json
import base64
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta

VN_TZ = timezone(timedelta(hours=7))
DEFAULT_REPO = "hiepfam-sketch/cafef-digest"
DEFAULT_BRANCH = "publish"
DEFAULT_TARGET_PATH = "index.html"


def _github_api_request(url, token, method="GET", payload=None, timeout_sec=60):
    """Gọi GitHub REST API với token xác thực."""
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "cafef-digest-publisher/1.0",
    }
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


def _get_existing_file_sha(repo, branch, target_path, token):
    """Lấy SHA hiện tại của file trên nhánh target (trả về None nếu file chưa tồn tại)."""
    url = f"https://api.github.com/repos/{repo}/contents/{target_path}?ref={branch}"
    try:
        info = _github_api_request(url, token, method="GET")
        return info.get("sha")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def publish_dashboard_to_github(
    html_file_path,
    repo=None,
    branch=None,
    target_path=DEFAULT_TARGET_PATH,
    token=None,
):
    """
    Đẩy file Dashboard HTML lên nhánh `publish` của GitHub để Render Static Site
    (hoặc GitHub Pages) tự động cập nhật website tĩnh.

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

    try:
        with open(html_file_path, "rb") as f:
            encoded_content = base64.b64encode(f.read()).decode("ascii")

        existing_sha = _get_existing_file_sha(target_repo, target_branch, target_path, auth_token)
        now_str = datetime.now(VN_TZ).strftime("%Y-%m-%d %H:%M (VN)")

        payload = {
            "message": f"Cập nhật Dashboard {now_str}",
            "content": encoded_content,
            "branch": target_branch,
        }
        if existing_sha:
            payload["sha"] = existing_sha

        put_url = f"https://api.github.com/repos/{target_repo}/contents/{target_path}"
        result = _github_api_request(put_url, auth_token, method="PUT", payload=payload)
        commit_sha = ((result.get("commit") or {}).get("sha") or "")[:7]
        print(
            f"[✓] Đã xuất bản {target_path} lên {target_repo}@{target_branch} "
            f"(commit {commit_sha}) -> Render Static Site sẽ tự cập nhật sau vài giây."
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
