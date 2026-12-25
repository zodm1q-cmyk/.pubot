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
