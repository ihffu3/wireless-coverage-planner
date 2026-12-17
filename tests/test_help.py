from fastapi.testclient import TestClient


def test_local_help_has_current_text_and_blocks_arbitrary_paths():
    from backend.app import app
    client = TestClient(app)
    for key, title in (("user-guide", "使用帮助"), ("model", "模型说明"),
                       ("limitations", "已知限制"), ("licenses", "第三方许可"),
                       ("about", "关于软件")):
        response = client.get(f"/api/help/{key}")
        assert response.status_code == 200
        data = response.json()
        assert data["title"] == title
        assert len(data["markdown"]) > 100
        assert data["softwareVersion"] == "1.1.0"
        assert data["modelVersion"] == "engineering-v1"
    assert client.get("/api/help/not-a-document").status_code == 404
    assert client.get("/api/help/%2e%2e%2frequirements.lock").status_code == 404


def test_missing_help_file_is_an_explicit_error(tmp_path, monkeypatch):
    import backend.app as service
    monkeypatch.setattr(service, "HELP_ROOT", tmp_path)
    response = TestClient(service.app).get("/api/help/model")
    assert response.status_code == 503
    assert "帮助资料" in response.json()["detail"]
