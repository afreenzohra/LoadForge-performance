import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import get_settings
from app.core.security import TargetNotAllowed, redact_headers, validate_target_url
from app.main import app
from app.schemas.schemas import TestConfig
from app.services import test_service


def test_valid_config_defaults(base_config):
    c = TestConfig(**base_config)
    assert c.thresholds.p95_ms == 800 and c.auth.type == "none"


@pytest.mark.parametrize("patch,msg", [
    ({"vus": 0}, "vus"), ({"duration_s": 0}, "duration"), ({"timeout_s": 999}, "timeout"),
    ({"think_time_s": -1}, "think"), ({"app_name": ""}, "app_name"), ({"app_type": "ftp"}, "app_type"),
    ({"method": "TRACE"}, "method"), ({"headers": {"Bad Header": "x"}}, "header"),
    ({"headers": {"X": "a\r\nInjected: 1"}}, "header"), ({"headers": {"Host": "evil"}}, "header"),
    ({"auth": {"type": "bearer"}}, "token"), ({"auth": {"type": "basic", "username": "u"}}, "password"),
    ({"method": "GET", "body": "{}"}, "body"),
    ({"method": "POST", "body": "{bad", "headers": {"Content-Type": "application/json"}}, "JSON"),
    ({"browser_mode": True}, "browser"),
    ({"endpoints": [{"name": "x", "path": "nope"}]}, "path"),
])
def test_invalid_configs_rejected(base_config, patch, msg):
    with pytest.raises(ValidationError) as e:
        TestConfig(**{**base_config, **patch})
    assert msg.lower() in str(e.value).lower()


@pytest.mark.parametrize("url", ["ftp://example.com", "javascript:alert(1)", "http://", "http://user:pw@example.com/", "", "file:///etc/passwd"])
def test_bad_urls(url):
    with pytest.raises(TargetNotAllowed):
        validate_target_url(url, allowed_schemes=("http", "https"), allow_private=False)


@pytest.mark.parametrize("url", ["http://localhost/x", "http://127.0.0.1:8000", "http://10.0.0.5", "http://192.168.1.1",
                                 "http://169.254.169.254/latest/meta-data", "http://[::1]/", "http://0.0.0.0", "http://172.16.0.1",
                                 "http://[::ffff:127.0.0.1]/", "http://foo.localhost"])
def test_ssrf_blocked_by_default(url):
    with pytest.raises(TargetNotAllowed):
        validate_target_url(url, allowed_schemes=("http", "https"), allow_private=False)
    assert validate_target_url(url, allowed_schemes=("http", "https"), allow_private=True)["is_private"]


def test_public_ip_allowed():
    assert validate_target_url("https://93.184.216.34/", allowed_schemes=("https",), allow_private=False)["is_private"] is False


def test_redact_headers():
    r = redact_headers({"Authorization": "Bearer x", "X-Api-Key": "k", "X-My-Token": "t", "Accept": "json"})
    assert r == {"Authorization": "***", "X-Api-Key": "***", "X-My-Token": "***", "Accept": "json"}


def test_limits_enforced(base_config, settings):
    with pytest.raises(test_service.ConfigRejected, match="maximum allowed"):
        test_service.validate_config(TestConfig(**{**base_config, "vus": settings.max_vus + 1}))
    with pytest.raises(test_service.ConfigRejected, match="duration"):
        test_service.validate_config(TestConfig(**{**base_config, "duration_s": settings.max_duration_seconds + 1}))
    with pytest.raises(test_service.ConfigRejected, match="maximum allowed"):
        test_service.validate_config(TestConfig(**{**base_config, "app_type": "website", "browser_mode": True,
                                                   "vus": settings.max_browser_vus + 1}))


def test_external_target_requires_authorization(base_config, monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_private_targets", False)
    cfg = {**base_config, "target_url": "https://93.184.216.34/"}
    with pytest.raises(test_service.ConfigRejected, match="authorised"):
        test_service.validate_config(TestConfig(**cfg))
    assert test_service.validate_config(TestConfig(**cfg, authorization_confirmed=True))["is_private"] is False
    with pytest.raises(test_service.ConfigRejected, match="SSRF"):
        test_service.validate_config(TestConfig(**{**base_config, "target_url": "http://127.0.0.1/"}))


def test_websocket_scheme_enforced(base_config):
    with pytest.raises(test_service.ConfigRejected, match="scheme"):
        test_service.validate_config(TestConfig(**{**base_config, "app_type": "websocket"}))


def test_api_request_validation():
    with TestClient(app) as c:
        assert c.post("/api/tests", json={"app_name": "x"}).status_code == 422
        assert c.post("/api/tests", json={"app_name": "x", "target_url": "http://127.0.0.1", "vus": 100000}).status_code == 422
        assert c.post("/api/tests", json={"app_name": "x", "target_url": "gopher://127.0.0.1"}).status_code == 422
        assert c.get("/api/tests/doesnotexist").status_code == 404
        assert c.get("/api/tests/x/report?format=exe").status_code == 422
        assert c.get("/api/health").json()["status"] == "ok"
        assert "smoke" in c.get("/api/profiles").json()
        r = c.post("/api/scripts/preview", json={"app_name": "x", "target_url": "http://127.0.0.1:1/a", "profile": "smoke"})
        assert r.status_code == 200 and "k6/http" in r.json()["script"]
