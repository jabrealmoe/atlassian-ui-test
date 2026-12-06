"""Attachments: upload via REST, visibility in the UI, and download integrity."""

from __future__ import annotations

import uuid

import pytest

from jira_testkit import selectors as S
from jira_testkit.diagnostics import settle

pytestmark = [pytest.mark.auth, pytest.mark.api, pytest.mark.write]


@pytest.fixture()
def uploaded(api, issue):
    key, _ = issue
    name = f"note-{uuid.uuid4().hex[:6]}.txt"
    content = b"line one\nline two\n42\n"
    result = api.add_attachment(key, name, content)
    assert isinstance(result, list) and result, f"upload returned {result!r}"
    return key, name, content, result[0]


def test_attachment_recorded_with_metadata(api, uploaded):
    key, name, content, meta = uploaded
    assert meta["filename"] == name
    assert meta["size"] == len(content), f"size {meta['size']} != {len(content)}"
    listed = [a["filename"] for a in api.attachments(key)]
    assert name in listed, f"{name} missing from issue attachments: {listed}"


def test_attachment_visible_on_issue_view(ui, uploaded):
    key, name, _, _ = uploaded
    page = ui.issue.open(key)
    settle(page.page, timeout=10)
    body = page.page.locator("body").inner_text()
    assert name in body, f"attachment {name} not rendered on the issue page"


def test_attachment_download_matches_upload(api, uploaded):
    _, _, content, meta = uploaded
    status, body = api.download(meta["content"])
    assert status == 200, f"download returned {status}"
    assert body == content, "downloaded bytes differ from what was uploaded"


def test_empty_upload_is_rejected(api, issue):
    key, _ = issue
    resp = api.ctx.post(
        f"{api.s.base_url}/rest/api/3/issue/{key}/attachments",
        headers={"Authorization": api._headers["Authorization"], "X-Atlassian-Token": "no-check"},
        multipart={"file": {"name": "empty.txt", "mimeType": "text/plain", "buffer": b""}},
        fail_on_status_code=False,
    )
    assert resp.status in (400, 403, 413, 415), f"empty file upload returned {resp.status}"


def test_attachment_marker_present_in_dom(ui, uploaded):
    key, _, _, _ = uploaded
    ui.issue.open(key)
    assert S.present(ui.page, "issue_attachments"), "no attachment region found in the issue DOM"
