"""Integration tests for GET /projects/{id}/storage."""

import io
import uuid
from unittest.mock import patch

from httpx import AsyncClient

from app.core.config import get_settings

settings = get_settings()


def _make_pdf_bytes() -> bytes:
    """Minimal valid-looking PDF bytes."""
    return b"%PDF-1.4 1 0 obj<</Type /Catalog>>endobj"


class TestProjectStorageInfo:
    async def test_empty_project_reports_zero_usage(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        proj = await client.post(
            "/api/v1/projects",
            json={"name": "Empty Storage Project"},
            headers=auth_headers,
        )
        project_id = proj.json()["id"]

        resp = await client.get(
            f"/api/v1/projects/{project_id}/storage",
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["project_id"] == project_id
        assert data["total_size_bytes"] == 0
        assert data["total_size_mb"] == 0
        assert data["limit_mb"] == settings.project_storage_limit_mb
        assert data["usage_percent"] == 0

    async def test_usage_reflects_uploaded_documents(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        proj = await client.post(
            "/api/v1/projects",
            json={"name": "Storage After Upload"},
            headers=auth_headers,
        )
        project_id = proj.json()["id"]

        content = _make_pdf_bytes()
        with patch("app.services.document_service.upload_file_to_s3"):
            await client.post(
                f"/api/v1/projects/{project_id}/documents",
                files={"files": ("a.pdf", io.BytesIO(content), "application/pdf")},
                headers=auth_headers,
            )

        resp = await client.get(
            f"/api/v1/projects/{project_id}/storage",
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_size_bytes"] == len(content)
        expected_pct = round(
            (len(content) / 1024 / 1024 / settings.project_storage_limit_mb) * 100, 1
        )
        assert data["usage_percent"] == expected_pct

    async def test_no_access_to_project_is_forbidden(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        await client.post(
            "/api/v1/auth/register",
            json={
                "login": "storage_intruder",
                "password": "Password123!",
                "repeat_password": "Password123!",
            },
        )
        login_resp = await client.post(
            "/api/v1/auth/login",
            json={"login": "storage_intruder", "password": "Password123!"},
        )
        intruder_headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

        proj = await client.post(
            "/api/v1/projects",
            json={"name": "Private Storage"},
            headers=auth_headers,
        )
        project_id = proj.json()["id"]

        resp = await client.get(
            f"/api/v1/projects/{project_id}/storage",
            headers=intruder_headers,
        )
        assert resp.status_code == 403

    async def test_nonexistent_project_is_not_found(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        resp = await client.get(
            f"/api/v1/projects/{uuid.uuid4()}/storage",
            headers=auth_headers,
        )
        assert resp.status_code == 404
