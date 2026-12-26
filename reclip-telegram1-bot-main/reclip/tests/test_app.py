import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as reclip_app


def test_health_endpoint():
    response = reclip_app.app.test_client().get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_info_rejects_non_http_urls():
    response = reclip_app.app.test_client().post("/api/info", json={"url": "file:///etc/passwd"})
    assert response.status_code == 400
    assert "http" in response.get_json()["error"].lower()


def test_download_rejects_invalid_format():
    response = reclip_app.app.test_client().post(
        "/api/download",
        json={"url": "https://example.com/video", "format": "archive"},
    )
    assert response.status_code == 400


def test_download_requires_a_valid_http_url():
    response = reclip_app.app.test_client().post(
        "/api/download",
        json={"url": "not-a-url", "format": "video"},
    )
    assert response.status_code == 400


def test_download_queue_rejects_excess_jobs(monkeypatch):
    client = reclip_app.app.test_client()
    monkeypatch.setattr(reclip_app, "MAX_ACTIVE_JOBS", 1)
    with reclip_app.jobs_lock:
        reclip_app.jobs.clear()
        reclip_app.jobs["aaaaaaaaaa"] = {"status": "queued", "created_at": 0, "updated_at": 0}
    response = client.post(
        "/api/download",
        json={"url": "https://example.com/video", "format": "video"},
    )
    assert response.status_code == 429
    assert "queue is full" in response.get_json()["error"].lower()
    with reclip_app.jobs_lock:
        reclip_app.jobs.clear()


def test_info_rejects_non_object_json():
    response = reclip_app.app.test_client().post("/api/info", json=["https://example.com"])
    assert response.status_code == 400
    assert "json object" in response.get_json()["error"].lower()


def test_download_rejects_malformed_url():
    response = reclip_app.app.test_client().post(
        "/api/download", json={"url": "https://[", "format": "video"}
    )
    assert response.status_code == 400
    assert "url" in response.get_json()["error"].lower()


def test_yt_dlp_common_args_add_optional_cookies_and_impersonation(tmp_path, monkeypatch):
    cookies = tmp_path / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    monkeypatch.setattr(reclip_app, "YT_DLP_COOKIES_FILE", str(cookies))
    monkeypatch.setattr(reclip_app, "YT_DLP_USER_AGENT", "ExampleBrowser/1.0")
    monkeypatch.setattr(reclip_app, "YT_DLP_PROXY", "http://proxy.example:8080")
    monkeypatch.setattr(reclip_app, "YT_DLP_GENERIC_IMPERSONATE", True)

    args = reclip_app._yt_dlp_common_args()

    assert args == [
        "--cookies", str(cookies),
        "--user-agent", "ExampleBrowser/1.0",
        "--proxy", "http://proxy.example:8080",
        "--extractor-args", "generic:impersonate",
    ]


def test_yt_dlp_common_args_skips_missing_cookie_file(tmp_path, monkeypatch):
    monkeypatch.setattr(reclip_app, "YT_DLP_COOKIES_FILE", str(tmp_path / "missing.txt"))
    monkeypatch.setattr(reclip_app, "YT_DLP_USER_AGENT", "")
    monkeypatch.setattr(reclip_app, "YT_DLP_PROXY", "")
    monkeypatch.setattr(reclip_app, "YT_DLP_GENERIC_IMPERSONATE", False)

    assert reclip_app._yt_dlp_common_args() == []


def test_friendly_extraction_error_explains_youtube_cookie_requirement():
    message = reclip_app._friendly_extraction_error(
        "ERROR: [youtube] abc: Sign in to confirm you're not a bot"
    )
    assert "YouTube requires a valid signed-in session" in message
    assert "secrets/cookies.txt" in message


def test_friendly_extraction_error_explains_generic_403():
    message = reclip_app._friendly_extraction_error(
        "ERROR: [generic] page: Unable to download webpage: HTTP Error 403: Forbidden"
    )
    assert "HTTP 403" in message
    assert "Codespaces server IP" in message
