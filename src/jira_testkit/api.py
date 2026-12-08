"""Jira Cloud REST API v3 client.

Uses Playwright's APIRequestContext so the whole suite has exactly one HTTP
dependency. Basic auth (email + API token) is supplied per request, which keeps
the client stateless and safe to share across xdist workers.
"""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any

from playwright.sync_api import APIRequestContext, APIResponse, Playwright

from .config import Settings


class ApiError(AssertionError):
    """Non-2xx REST response; the message carries the Jira error body."""


def _adf(text: str) -> dict[str, Any]:
    """Wrap plain text into a single-paragraph Atlassian Document Format doc."""
    return {
        "type": "doc",
        "version": 1,
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}],
    }


def adf_text(node: Any) -> str:
    """Flatten an ADF document (or plain string) back to text."""
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return ""
    out = [node.get("text", "")]
    for child in node.get("content") or []:
        out.append(adf_text(child))
        if child.get("type") in {"paragraph", "heading", "listItem", "codeBlock"}:
            out.append("\n")
    return "".join(out)


class JiraApi:
    def __init__(self, ctx: APIRequestContext, settings: Settings, token: str | None = None):
        self.ctx = ctx
        self.s = settings
        secret = token if token is not None else settings.api_token
        token = base64.b64encode(f"{settings.email}:{secret}".encode()).decode()
        self._headers = {
            "Authorization": f"Basic {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Atlassian-Token": "no-check",
        }

    # ---------------------------------------------------------------- plumbing
    def request(
        self,
        method: str,
        path: str,
        *,
        data: Any = None,
        params: dict[str, Any] | None = None,
        fail: bool = True,
    ) -> tuple[int, Any]:
        url = path if path.startswith("http") else f"{self.s.base_url}/rest/api/3{path}"
        kwargs: dict[str, Any] = {"headers": self._headers, "fail_on_status_code": False}
        if data is not None:
            kwargs["data"] = json.dumps(data)
        if params:
            kwargs["params"] = {k: str(v) for k, v in params.items()}
        resp: APIResponse = getattr(self.ctx, method.lower())(url, **kwargs)
        status = resp.status
        try:
            body = resp.json()
        except Exception:  # noqa: BLE001 - empty or non-JSON body
            body = resp.text()
        if fail and not 200 <= status < 300:
            raise ApiError(f"{method} {path} -> {status}\n{json.dumps(body, indent=2)[:2000]}")
        return status, body

    def get(self, path: str, **kw: Any) -> Any:
        return self.request("GET", path, **kw)[1]

    def post(self, method_path: str, data: Any, **kw: Any) -> Any:
        return self.request("POST", method_path, data=data, **kw)[1]

    def put(self, path: str, data: Any, **kw: Any) -> Any:
        return self.request("PUT", path, data=data, **kw)[1]

    def delete(self, path: str, **kw: Any) -> Any:
        return self.request("DELETE", path, **kw)[1]

    # ------------------------------------------------------------------ reads
    def myself(self) -> dict[str, Any]:
        return self.get("/myself")

    def projects(self, limit: int = 50) -> list[dict[str, Any]]:
        body = self.get("/project/search", params={"maxResults": limit, "orderBy": "name"})
        return body.get("values", [])

    def project(self, key: str) -> dict[str, Any]:
        return self.get(f"/project/{key}")

    def issue(self, key: str, fields: str = "summary,status,assignee,issuetype,project,description") -> dict:
        return self.get(f"/issue/{key}", params={"fields": fields})

    def transitions(self, key: str) -> list[dict[str, Any]]:
        return self.get(f"/issue/{key}/transitions").get("transitions", [])

    def fields(self) -> list[dict[str, Any]]:
        return self.get("/field")

    def issue_types(self, project_key: str) -> list[dict[str, Any]]:
        body = self.get(f"/issue/createmeta/{project_key}/issuetypes", params={"maxResults": 50})
        return body.get("values", body.get("issueTypes", []))

    def search(self, jql: str, fields: str = "summary,status", limit: int = 50) -> dict[str, Any]:
        """New JQL endpoint, with a fallback to the legacy /search for older sites."""
        status, body = self.request(
            "GET",
            "/search/jql",
            params={"jql": jql, "maxResults": limit, "fields": fields},
            fail=False,
        )
        if status in (400, 404, 410, 501):
            status, body = self.request(
                "GET", "/search", params={"jql": jql, "maxResults": limit, "fields": fields}, fail=False
            )
        if not 200 <= status < 300:
            raise ApiError(f"JQL search failed {status}: {json.dumps(body)[:800]}")
        return body

    def comments(self, key: str) -> list[dict[str, Any]]:
        return self.get(f"/issue/{key}/comment").get("comments", [])

    # ----------------------------------------------------------------- writes
    def create_issue(
        self,
        project_key: str,
        summary: str,
        issue_type: str = "Task",
        description: str | None = None,
        extra_fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "project": {"key": project_key},
            "issuetype": {"name": issue_type},
            "summary": summary,
        }
        if description:
            fields["description"] = _adf(description)
        fields.update(extra_fields or {})
        return self.post("/issue", {"fields": fields})

    def update_issue(self, key: str, fields: dict[str, Any]) -> int:
        return self.request("PUT", f"/issue/{key}", data={"fields": fields})[0]

    def delete_issue(self, key: str, delete_subtasks: bool = True) -> int:
        return self.request(
            "DELETE", f"/issue/{key}", params={"deleteSubtasks": str(delete_subtasks).lower()}
        )[0]

    def add_comment(self, key: str, text: str) -> dict[str, Any]:
        return self.post(f"/issue/{key}/comment", {"body": _adf(text)})

    def transition(self, key: str, transition_id: str) -> int:
        return self.request("POST", f"/issue/{key}/transitions", data={"transition": {"id": transition_id}})[0]

    def add_attachment(self, key: str, filename: str, content: bytes, mime: str = "text/plain") -> list:
        """Multipart upload; Jira requires X-Atlassian-Token: no-check (set in headers)."""
        url = f"{self.s.base_url}/rest/api/3/issue/{key}/attachments"
        resp = self.ctx.post(
            url,
            headers={"Authorization": self._headers["Authorization"], "X-Atlassian-Token": "no-check"},
            multipart={"file": {"name": filename, "mimeType": mime, "buffer": content}},
            fail_on_status_code=False,
        )
        if resp.status >= 300:
            raise ApiError(f"attachment upload -> {resp.status}: {resp.text()[:400]}")
        return resp.json()

    def download(self, path: str) -> tuple[int, bytes]:
        """Fetch a content URL (attachment, avatar) with credentials attached."""
        url = path if path.startswith("http") else f"{self.s.base_url}{path}"
        resp = self.ctx.get(
            url, headers={"Authorization": self._headers["Authorization"]}, fail_on_status_code=False
        )
        return resp.status, resp.body()

    def attachments(self, key: str) -> list[dict[str, Any]]:
        return self.get(f"/issue/{key}", params={"fields": "attachment"})["fields"].get("attachment", [])

    def transition_by_name(self, key: str, *names: str) -> str:
        available = {t["name"].lower(): t["id"] for t in self.transitions(key)}
        for name in names:
            if name.lower() in available:
                self.transition(key, available[name.lower()])
                return name
        raise ApiError(f"none of {names} available; have {sorted(available)}")

    # ------------------------------------------------------------- convenience
    def create_tagged_issue(self, project_key: str, prefix: str, **kw: Any) -> tuple[str, str]:
        """Create an issue whose summary carries a unique marker; return (key, marker)."""
        marker = f"{prefix}-{uuid.uuid4().hex[:8]}"
        issue = self.create_issue(project_key, f"[{marker}] automated test issue", **kw)
        return issue["key"], marker


def api_client(
    playwright: Playwright, settings: Settings, token: str | None = None
) -> tuple[JiraApi, APIRequestContext]:
    ctx = playwright.request.new_context(
        base_url=settings.base_url,
        extra_http_headers={"Accept": "application/json"},
        timeout=settings.timeout_ms,
        ignore_https_errors=settings.ignore_https_errors,
    )
    return JiraApi(ctx, settings, token=token), ctx
