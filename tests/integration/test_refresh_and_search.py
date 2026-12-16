"""Tests for refresh token rotation and project search."""

from httpx import AsyncClient

from app.core.limiter import limiter

# ── Refresh token flow ────────────────────────────────────────────────────────


class TestRefreshToken:
    async def test_login_returns_token_pair(self, client: AsyncClient) -> None:
        await client.post(
            "/api/v1/auth/register",
            json={
                "login": "rt_user1",
                "password": "Password123!",
                "repeat_password": "Password123!",
            },
        )
        resp = await client.post(
            "/api/v1/auth/login",
            json={"login": "rt_user1", "password": "Password123!"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"
        assert data["access_expires_in"] == 60 * 60
        assert data["refresh_expires_in"] == 7 * 86400

    async def test_refresh_returns_new_pair(self, client: AsyncClient) -> None:
        await client.post(
            "/api/v1/auth/register",
            json={
                "login": "rt_user2",
                "password": "Password123!",
                "repeat_password": "Password123!",
            },
        )
        login = await client.post(
            "/api/v1/auth/login",
            json={"login": "rt_user2", "password": "Password123!"},
        )
        old_refresh = login.json()["refresh_token"]
        old_access = login.json()["access_token"]

        resp = await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": old_refresh},
        )
        assert resp.status_code == 200
        new_data = resp.json()
        assert "access_token" in new_data
        assert "refresh_token" in new_data
        # New tokens must differ from old ones
        assert new_data["access_token"] != old_access
        assert new_data["refresh_token"] != old_refresh

    async def test_old_refresh_token_invalid_after_rotation(self, client: AsyncClient) -> None:
        await client.post(
            "/api/v1/auth/register",
            json={
                "login": "rt_user3",
                "password": "Password123!",
                "repeat_password": "Password123!",
            },
        )
        login = await client.post(
            "/api/v1/auth/login",
            json={"login": "rt_user3", "password": "Password123!"},
        )
        old_refresh = login.json()["refresh_token"]

        # First rotation — valid
        await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})

        # Second use of old token — must fail (rotation revokes it)
        resp = await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": old_refresh},
        )
        assert resp.status_code == 401

    async def test_reuse_detection_revokes_all_sessions(self, client: AsyncClient) -> None:
        """Using a rotated token should revoke ALL sessions for security."""
        await client.post(
            "/api/v1/auth/register",
            json={
                "login": "rt_user4",
                "password": "Password123!",
                "repeat_password": "Password123!",
            },
        )
        login = await client.post(
            "/api/v1/auth/login",
            json={"login": "rt_user4", "password": "Password123!"},
        )
        token_a = login.json()["refresh_token"]

        # Rotate once — token_b is valid, token_a is revoked
        rotate1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": token_a})
        token_b = rotate1.json()["refresh_token"]

        # Attacker replays token_a → triggers reuse detection → all sessions revoked
        reuse_resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": token_a})
        assert reuse_resp.status_code == 401

        # token_b should also be invalid now (all sessions revoked)
        resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": token_b})
        assert resp.status_code == 401

    async def test_invalid_refresh_token_rejected(self, client: AsyncClient) -> None:
        resp = await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": "completely-fake-token"},
        )
        assert resp.status_code == 401

    async def test_logout_revokes_refresh_token(self, client: AsyncClient) -> None:
        await client.post(
            "/api/v1/auth/register",
            json={
                "login": "rt_logout",
                "password": "Password123!",
                "repeat_password": "Password123!",
            },
        )
        login = await client.post(
            "/api/v1/auth/login",
            json={"login": "rt_logout", "password": "Password123!"},
        )
        refresh = login.json()["refresh_token"]

        logout = await client.post("/api/v1/auth/logout", json={"refresh_token": refresh})
        assert logout.status_code == 200

        # Token should now be invalid
        resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
        assert resp.status_code == 401

    async def test_logout_is_rate_limited(self, client: AsyncClient) -> None:
        """
        /auth/logout takes no auth beyond the refresh token itself, like
        /auth/refresh — without a limit it's just as free for an attacker to
        hammer. Unlike /auth/refresh, revoking an unknown token is a silent
        no-op (200), so the pre-limit responses are 200s, not 401s. The
        limiter is disabled in the test env by default (see core/limiter.py)
        — flip it on just for this test.
        """
        limiter.enabled = True
        try:
            statuses = []
            for _ in range(11):
                resp = await client.post(
                    "/api/v1/auth/logout", json={"refresh_token": "not-a-real-token"}
                )
                statuses.append(resp.status_code)
            assert statuses[:10] == [200] * 10
            assert statuses[10] == 429
        finally:
            limiter.enabled = False

    async def test_new_access_token_authorizes_requests(self, client: AsyncClient) -> None:
        await client.post(
            "/api/v1/auth/register",
            json={
                "login": "rt_auth_check",
                "password": "Password123!",
                "repeat_password": "Password123!",
            },
        )
        login = await client.post(
            "/api/v1/auth/login",
            json={"login": "rt_auth_check", "password": "Password123!"},
        )
        refresh = login.json()["refresh_token"]

        rotate = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
        new_access = rotate.json()["access_token"]

        # New access token must work for protected endpoints
        resp = await client.get(
            "/api/v1/projects",
            headers={"Authorization": f"Bearer {new_access}"},
        )
        assert resp.status_code == 200

    async def test_refresh_is_rate_limited(self, client: AsyncClient) -> None:
        """
        /auth/refresh takes no auth, so without a rate limit it's a free endpoint
        for an attacker to hammer. The limiter is disabled in the test env by
        default (see core/limiter.py) — flip it on just for this test.
        """
        limiter.enabled = True
        try:
            statuses = []
            for _ in range(21):
                resp = await client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": "not-a-real-token"}
                )
                statuses.append(resp.status_code)
            assert statuses[:20] == [401] * 20
            assert statuses[20] == 429
        finally:
            limiter.enabled = False


# ── Search ────────────────────────────────────────────────────────────────────


class TestProjectSearch:
    async def test_search_by_name(self, client: AsyncClient, auth_headers: dict) -> None:
        await client.post(
            "/api/v1/projects",
            json={"name": "Alpha Analytics", "description": "data pipeline"},
            headers=auth_headers,
        )
        await client.post(
            "/api/v1/projects",
            json={"name": "Beta Backend", "description": "api service"},
            headers=auth_headers,
        )

        resp = await client.get("/api/v1/projects?search=Alpha", headers=auth_headers)
        assert resp.status_code == 200
        items = resp.json()["items"]
        assert all("Alpha" in p["name"] for p in items)

    async def test_search_by_description(self, client: AsyncClient, auth_headers: dict) -> None:
        await client.post(
            "/api/v1/projects",
            json={"name": "Gamma Project", "description": "machine learning pipeline"},
            headers=auth_headers,
        )

        resp = await client.get("/api/v1/projects?search=machine+learning", headers=auth_headers)
        assert resp.status_code == 200
        names = [p["name"] for p in resp.json()["items"]]
        assert "Gamma Project" in names

    async def test_search_case_insensitive(self, client: AsyncClient, auth_headers: dict) -> None:
        await client.post(
            "/api/v1/projects",
            json={"name": "Delta Dashboard"},
            headers=auth_headers,
        )

        resp = await client.get("/api/v1/projects?search=delta", headers=auth_headers)
        assert resp.status_code == 200
        names = [p["name"] for p in resp.json()["items"]]
        assert "Delta Dashboard" in names

    async def test_search_no_match_returns_empty(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        resp = await client.get("/api/v1/projects?search=xyznonexistent999", headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["meta"]["total"] == 0

    async def test_search_empty_string_returns_all(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        resp_all = await client.get("/api/v1/projects", headers=auth_headers)
        resp_empty = await client.get("/api/v1/projects?search=", headers=auth_headers)
        assert resp_all.json()["meta"]["total"] == resp_empty.json()["meta"]["total"]

    async def test_search_with_literal_percent_is_not_treated_as_wildcard(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        # Unescaped, "%" in the search term is a SQL LIKE wildcard matching any
        # run of characters, so searching for "100%" would also match names
        # that merely start with "100" but have no percent sign at all.
        await client.post(
            "/api/v1/projects",
            json={"name": "100% Done Project"},
            headers=auth_headers,
        )
        await client.post(
            "/api/v1/projects",
            json={"name": "100 Percent Complete"},
            headers=auth_headers,
        )

        resp = await client.get("/api/v1/projects?search=100%25", headers=auth_headers)
        assert resp.status_code == 200
        names = [p["name"] for p in resp.json()["items"]]
        assert "100% Done Project" in names
        assert "100 Percent Complete" not in names

    async def test_search_with_literal_underscore_is_not_treated_as_wildcard(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        # Unescaped, "_" in the search term is a SQL LIKE wildcard matching any
        # single character, so searching for "report_v1" would also match
        # names like "reportxv1" that have some other character in its place.
        await client.post(
            "/api/v1/projects",
            json={"name": "report_v1"},
            headers=auth_headers,
        )
        await client.post(
            "/api/v1/projects",
            json={"name": "reportxv1"},
            headers=auth_headers,
        )

        resp = await client.get("/api/v1/projects?search=report_v1", headers=auth_headers)
        assert resp.status_code == 200
        names = [p["name"] for p in resp.json()["items"]]
        assert "report_v1" in names
        assert "reportxv1" not in names

    async def test_search_combined_with_pagination(
        self, client: AsyncClient, auth_headers: dict
    ) -> None:
        for i in range(3):
            await client.post(
                "/api/v1/projects",
                json={"name": f"Epsilon Project {i}"},
                headers=auth_headers,
            )

        resp = await client.get(
            "/api/v1/projects?search=Epsilon&page=1&size=2",
            headers=auth_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["items"]) <= 2
        assert data["meta"]["total"] >= 3
