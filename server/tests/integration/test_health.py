async def test_health_returns_ok(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_health_tells_the_deployed_commit(client, monkeypatch):
    """배포 작업이 새 코드가 떴는지 이것으로 안다. Render가 커밋을 환경 변수로 준다."""
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abc123")
    assert (await client.get("/health")).json() == {"status": "ok", "commit": "abc123"}
