"""Pydantic schemas: the *only* inputs the execution engine accepts."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.security import validate_headers

AppType = Literal["rest_api", "website", "web_app", "mobile_backend", "websocket"]
Method = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
Profile = Literal["smoke", "load", "stress", "spike", "soak", "custom"]
AuthType = Literal["none", "bearer", "basic", "api_key"]


class Auth(BaseModel):
    type: AuthType = "none"
    token: Optional[str] = Field(default=None, max_length=4096)  # bearer token / api key value
    username: Optional[str] = Field(default=None, max_length=256)
    password: Optional[str] = Field(default=None, max_length=256)
    header_name: str = Field(default="X-API-Key", max_length=100)  # for api_key

    @model_validator(mode="after")
    def _check(self):
        if self.type in ("bearer", "api_key") and not self.token:
            raise ValueError(f"'{self.type}' authentication requires a token")
        if self.type == "basic" and not (self.username and self.password):
            raise ValueError("basic authentication requires username and password")
        if self.type == "api_key":
            validate_headers({self.header_name: "x"})
        return self


class Endpoint(BaseModel):
    """One request in a multi-endpoint scenario (e.g. imported from OpenAPI)."""
    name: str = Field(max_length=200)
    method: Method = "GET"
    path: str = Field(max_length=2048)  # path+query appended to target_url, or absolute path
    headers: dict[str, str] = Field(default_factory=dict)
    body: Optional[str] = Field(default=None, max_length=200_000)
    expected_status: Optional[int] = Field(default=None, ge=100, le=599)

    @field_validator("path")
    @classmethod
    def _path(cls, v: str):
        if not v.startswith("/"):
            raise ValueError("endpoint path must start with '/'")
        if "\n" in v or "\r" in v:
            raise ValueError("invalid endpoint path")
        return v


class Thresholds(BaseModel):
    p95_ms: float = Field(default=800, gt=0, le=600_000)
    p99_ms: float = Field(default=1500, gt=0, le=600_000)
    avg_ms: Optional[float] = Field(default=None, gt=0, le=600_000)
    error_rate_pct: float = Field(default=1.0, ge=0, le=100)
    min_check_pass_pct: float = Field(default=95.0, ge=0, le=100)


class TestConfig(BaseModel):
    __test__ = False
    model_config = ConfigDict(str_strip_whitespace=True)

    app_name: str = Field(min_length=1, max_length=120)
    target_url: str = Field(min_length=1, max_length=2048)
    app_type: AppType = "rest_api"
    method: Method = "GET"
    headers: dict[str, str] = Field(default_factory=dict)
    auth: Auth = Field(default_factory=Auth)
    body: Optional[str] = Field(default=None, max_length=200_000)
    endpoints: list[Endpoint] = Field(default_factory=list, max_length=50)

    profile: Profile = "load"
    vus: int = Field(default=10, ge=1)
    duration_s: int = Field(default=60, ge=1)
    ramp_up_s: int = Field(default=10, ge=0)
    think_time_s: float = Field(default=1.0, ge=0, le=60)
    timeout_s: int = Field(default=30, ge=1, le=300)

    thresholds: Thresholds = Field(default_factory=Thresholds)
    browser_mode: bool = False  # website/web_app: use k6 browser (real Chromium)
    ws_messages: list[str] = Field(default_factory=list, max_length=20)  # websocket payloads
    body_must_contain: Optional[str] = Field(default=None, max_length=200)  # extra check on the response body
    authorization_confirmed: bool = False  # user attests they may load-test the target

    @field_validator("headers")
    @classmethod
    def _headers(cls, v: dict[str, str]):
        if len(v) > 40:
            raise ValueError("too many headers (max 40)")
        validate_headers(v)
        return v

    @field_validator("body")
    @classmethod
    def _body(cls, v: Optional[str]):
        return v if v else None

    @model_validator(mode="after")
    def _cross(self):
        if self.body and self.app_type in ("rest_api", "mobile_backend", "web_app") and self.method in ("GET", "HEAD"):
            raise ValueError(f"{self.method} requests cannot have a request body")
        if self.body and self.headers.get("Content-Type", self.headers.get("content-type", "")).startswith("application/json"):
            try:
                json.loads(self.body)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Request body is not valid JSON: {exc.msg}") from exc
        if self.browser_mode and self.app_type not in ("website", "web_app"):
            raise ValueError("browser_mode is only available for website / web_app tests")
        if self.app_type == "websocket" and self.method != "GET":
            self.method = "GET"
        return self


class EndpointStats(BaseModel):
    name: str
    method: str | None = None
    requests: int
    avg_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float
    error_pct: float
    status_counts: dict[str, int] = {}


class TestRunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    __test__ = False
    id: str
    app_name: str
    app_type: str
    target_url: str
    profile: str
    status: str
    progress: float
    planned_duration_s: int
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error_message: str | None = None
    total_requests: int | None = None
    avg_ms: float | None = None
    p95_ms: float | None = None
    p99_ms: float | None = None
    rps: float | None = None
    error_pct: float | None = None
    thresholds_passed: int | None = None

    @field_validator("created_at", "started_at", "finished_at")
    @classmethod
    def _utc(cls, v):
        # SQLite drops tzinfo; everything is stored in UTC
        return v.replace(tzinfo=timezone.utc) if v is not None and v.tzinfo is None else v


class TestRunDetail(TestRunSummary):
    config: dict[str, Any]
    exit_code: int | None = None
    log_tail: str | None = None
    analysis: dict[str, Any] | None = None
    ai_insights: dict[str, Any] | None = None
    script_path: str | None = None
    live: dict[str, Any] | None = None  # in-memory snapshot while running
