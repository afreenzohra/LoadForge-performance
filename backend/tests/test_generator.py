import json
import re

import pytest

from app.performance.k6_generator import build_env, build_stages, generate_script, total_duration_s
from app.schemas.schemas import TestConfig


def mk(base, **kw):
    return TestConfig(**{**base, **kw})


@pytest.mark.parametrize("profile", ["smoke", "load", "stress", "spike", "soak", "custom"])
def test_every_profile_generates_valid_script(base_config, profile):
    js = generate_script(mk(base_config, profile=profile))
    assert "export const options" in js and "export default function" in js
    assert "http_req_duration" in js and "p(95)<800" in js and "rate<0.01" in js
    # options block is valid JSON
    m = re.search(r"export const options = (\{.*?\n\});", js, re.S)
    opts = json.loads(m.group(1))
    assert "main" in opts["scenarios"]


def test_executors_per_profile(base_config):
    assert build_stages(mk(base_config, profile="smoke", vus=3, duration_s=30)) == [{"duration": "30s", "target": 3}]
    assert "constant-vus" in generate_script(mk(base_config, profile="smoke"))
    assert "ramping-vus" in generate_script(mk(base_config, profile="load"))


def test_stress_steps_up_to_peak(base_config):
    st = build_stages(mk(base_config, profile="stress", vus=100, duration_s=200, ramp_up_s=10))
    targets = [s["target"] for s in st]
    assert max(targets) == 100 and targets[:2] == [25, 25] and targets[-1] == 0
    assert targets == sorted(targets[:-1]) + [0]


def test_spike_shape(base_config):
    st = build_stages(mk(base_config, profile="spike", vus=100, duration_s=100, ramp_up_s=5))
    t = [s["target"] for s in st]
    assert t[0] == 10 and 100 in t and t[-1] == 0


def test_never_exceeds_configured_vus(base_config):
    for p in ("load", "stress", "spike", "soak", "custom"):
        assert max(s["target"] for s in build_stages(mk(base_config, profile=p, vus=37))) <= 37


def test_total_duration(base_config):
    cfg = mk(base_config, profile="load", duration_s=60, ramp_up_s=20)
    assert total_duration_s(cfg) == 20 + 60 + 15 + 10 - 0 - (0)  # ramp-down is min(ramp,15)


def test_user_values_never_interpolated_into_script(base_config):
    evil = "'); require('k6/x/exec').command('calc'); ('"
    cfg = mk(base_config, headers={"X-Test": evil}, body=evil, method="POST",
             auth={"type": "bearer", "token": "tok-123456"}, app_name=evil, target_url="http://127.0.0.1:9/a?x=1")
    js = generate_script(cfg)
    assert evil not in js and "tok-123456" not in js and "127.0.0.1" not in js
    env = build_env(cfg)
    assert json.loads(env["LF_HEADERS"])["Authorization"] == "Bearer tok-123456"
    assert json.loads(env["LF_ENDPOINTS"])[0]["body"] == evil


def test_auth_variants(base_config):
    h = lambda **a: json.loads(build_env(mk(base_config, auth=a))["LF_HEADERS"])  # noqa: E731
    assert h(type="basic", username="u", password="p")["Authorization"] == "Basic dTpw"
    assert h(type="api_key", token="k", header_name="X-Key")["X-Key"] == "k"
    assert "Authorization" not in h(type="none")


def test_endpoints_joined_to_base(base_config):
    cfg = mk(base_config, target_url="https://api.example.com/v1/",
             endpoints=[{"name": "u", "method": "GET", "path": "/users?x=1"}])
    assert json.loads(build_env(cfg)["LF_ENDPOINTS"])[0]["url"] == "https://api.example.com/v1/users?x=1"


def test_private_ip_blacklist_toggle(base_config):
    cfg = mk(base_config)
    assert "blacklistIPs" in generate_script(cfg, allow_private=False)
    assert "blacklistIPs" not in generate_script(cfg, allow_private=True)


def test_websocket_and_browser_templates(base_config):
    ws = generate_script(mk(base_config, app_type="websocket", target_url="ws://x/y", ws_messages=["a"]))
    assert "k6/ws" in ws and "ws_msg_rtt" in ws
    br = generate_script(mk(base_config, app_type="website", browser_mode=True, vus=2))
    assert "k6/browser" in br and '"browser"' in br


def test_body_check_optional(base_config):
    plain = generate_script(mk(base_config))
    assert '"discardResponseBodies": true' in plain
    cfg = mk(base_config, body_must_contain='"outcome":"success"')
    js = generate_script(cfg)
    assert '"discardResponseBodies": false' in js and "body contains expected text" in js
    assert '"outcome":"success"' not in js and build_env(cfg)["LF_BODY_CONTAINS"] == '"outcome":"success"'
