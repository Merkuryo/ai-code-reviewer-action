#!/usr/bin/env python3
"""GitHub API helper for AI Code Reviewer."""

import base64
import requests
from typing import Optional


class GitHubAPI:
    BASE = "https://api.github.com"

    def __init__(self, token: str, repository: str):
        self.token = token
        self.repository = repository
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github.v3+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
        )

    def _url(self, path: str) -> str:
        return f"{self.BASE}/repos/{self.repository}{path}"

    def get_pr_files(self, pr_number: int) -> list[dict]:
        """Get list of files changed in a PR (handles pagination)."""
        all_files = []
        page = 1
        while True:
            resp = self.session.get(
                self._url(f"/pulls/{pr_number}/files"),
                params={"per_page": 100, "page": page},
            )
            resp.raise_for_status()
            files = resp.json()
            if not files:
                break
            all_files.extend(files)
            if len(files) < 100:
                break
            page += 1
        return all_files

    def get_file_content(self, filename: str, ref: str) -> Optional[str]:
        """Get file content at a specific git ref."""
        try:
            resp = self.session.get(
                self._url(f"/contents/{filename}"),
                params={"ref": ref},
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            data = resp.json()
            if data.get("encoding") == "base64":
                return base64.b64decode(data["content"]).decode("utf-8", errors="replace")
            return data.get("content", "")
        except Exception:
            return None

    def post_review_comment(
        self,
        pr_number: int,
        commit_sha: str,
        filename: str,
        line: int,
        body: str,
    ) -> dict:
        """Post an inline review comment on a specific line of a PR diff."""
        resp = self.session.post(
            self._url(f"/pulls/{pr_number}/comments"),
            json={
                "body": body,
                "commit_id": commit_sha,
                "path": filename,
                "line": line,
                "side": "RIGHT",
            },
        )
        if resp.status_code not in (200, 201):
            raise Exception(f"GitHub API error {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    def post_pr_comment(self, pr_number: int, body: str) -> dict:
        """Post a general (issue-style) comment on a PR."""
        resp = self.session.post(
            self._url(f"/issues/{pr_number}/comments"),
            json={"body": body},
        )
        resp.raise_for_status()
        return resp.json()

    def create_review(
        self,
        pr_number: int,
        commit_sha: str,
        body: str,
        event: str = "COMMENT",
        comments: Optional[list[dict]] = None,
    ) -> dict:
        """Create a PR review submission with optional batch inline comments."""
        payload = {
            "commit_id": commit_sha,
            "body": body,
            "event": event,
            "comments": comments or [],
        }
        resp = self.session.post(
            self._url(f"/pulls/{pr_number}/reviews"),
            json=payload,
        )
        resp.raise_for_status()
        return resp.json()
