from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.routes import create_app
from tests.conftest import RAW_EXPERIENCE
from tests.test_generation_service import FakeCodexRunner, SuccessfulPdfRenderer, make_service


def make_client(application) -> TestClient:
    client = TestClient(application, base_url="http://127.0.0.1:8765")
    client.headers.update({"X-Resume-Token": application.state.api_token})
    return client


def wait_for_job(client: TestClient, job_id: str) -> dict:
    for _ in range(100):
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200
        payload = response.json()
        if payload["state"] in {"completed", "failed"}:
            return payload
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_home_status_cache_and_full_http_job(tmp_path) -> None:
    service = make_service(tmp_path, FakeCodexRunner(), SuccessfulPdfRenderer())
    application = create_app(service.settings, service=service)
    with make_client(application) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert "岗位 JD" in home.text
        assert "载入上次保存经历" in home.text
        assert "生成定制简历" in home.text

        status = client.get("/api/status")
        assert status.status_code == 200
        assert status.json()["available"] is True

        save = client.post("/api/experience", json={"experience_text": RAW_EXPERIENCE})
        assert save.status_code == 200
        cached = client.get("/api/experience").json()
        assert cached["available"] is True
        assert cached["experience_text"] == RAW_EXPERIENCE.strip()

        response = client.post(
            "/api/jobs",
            json={
                "jd": "目标公司招聘 Python 后端开发，要求 FastAPI。",
                "experience_mode": "cached",
                "experience_text": "",
                "save_experience": False,
                "output_dir": str(tmp_path / "web-output"),
            },
        )
        assert response.status_code == 202
        job = wait_for_job(client, response.json()["job_id"])
        assert job["state"] == "completed"
        assert job["progress"] == 100
        assert job["docx_path"].endswith(".docx")
        assert job["pdf_path"].endswith(".pdf")


def test_empty_jd_returns_actionable_job_error(tmp_path) -> None:
    service = make_service(tmp_path, FakeCodexRunner(), SuccessfulPdfRenderer())
    with make_client(create_app(service.settings, service=service)) as client:
        response = client.post(
            "/api/jobs",
            json={
                "jd": " ",
                "experience_mode": "pasted",
                "experience_text": RAW_EXPERIENCE,
                "save_experience": False,
                "output_dir": str(tmp_path / "out"),
            },
        )
        job = wait_for_job(client, response.json()["job_id"])
        assert job["state"] == "failed"
        assert job["error"]["code"] == "JD_EMPTY"
        assert "岗位 JD" in job["error"]["message"]
        assert "Traceback" not in str(job)


def test_unknown_job_is_safe_404(tmp_path) -> None:
    service = make_service(tmp_path, FakeCodexRunner(), SuccessfulPdfRenderer())
    with make_client(create_app(service.settings, service=service)) as client:
        response = client.get("/api/jobs/not-a-job")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_api_rejects_missing_token_host_and_cross_origin(tmp_path) -> None:
    service = make_service(tmp_path, FakeCodexRunner(), SuccessfulPdfRenderer())
    application = create_app(service.settings, service=service)
    with TestClient(application, base_url="http://127.0.0.1:8765") as client:
        missing = client.get("/api/experience")
        assert missing.status_code == 403
        assert missing.json()["error"]["code"] == "LOCAL_ACCESS_DENIED"

        headers = {"X-Resume-Token": application.state.api_token}
        hostile_origin = client.get(
            "/api/experience",
            headers={**headers, "Origin": "https://evil.example"},
        )
        assert hostile_origin.status_code == 403

        hostile_host = client.get(
            "/api/experience",
            headers={**headers, "Host": "resume.evil.example"},
        )
        assert hostile_host.status_code == 403

        allowed = client.get(
            "/api/experience",
            headers={**headers, "Origin": "http://localhost:8765"},
        )
        assert allowed.status_code == 200
