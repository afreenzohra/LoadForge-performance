"""Optional LLM analysis. The platform never depends on it.

Guard-rails against invented bottlenecks:
1. The model only receives a flat dictionary of *measured facts* (no raw config, no secrets).
2. It must return JSON where every insight cites fact keys as evidence.
3. The server drops any insight whose evidence keys don't exist in the facts.
"""
from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.core.config import Settings

SYSTEM_PROMPT = (
    "You are a senior performance engineer reviewing the results of a k6 load test. "
    "Use ONLY the facts provided. Never invent causes, technologies or numbers that are not in the facts. "
    "If evidence is insufficient to name a bottleneck, say what additional data would be needed. "
    "Respond with JSON only, in this schema: "
    '{"summary": "<3-5 sentence plain-English summary>", '
    '"insights": [{"title": str, "explanation": str, "evidence": [<fact keys you relied on>], "suggestion": str}]}. '
    "Each insight MUST list at least one evidence key copied exactly from the facts object. "
    "Explain every failed threshold. Mark hypotheses as hypotheses."
)


def is_configured(settings: Settings) -> bool:
    return bool(settings.llm_api_key.strip())


def build_facts(analysis: dict[str, Any]) -> dict[str, Any]:
    facts: dict[str, Any] = {}
    for k, v in analysis["summary"].items():
        facts[f"summary.{k}"] = v
    for t in analysis["thresholds"]:
        facts[f"threshold.{t['key']}"] = f"{'PASS' if t['passed'] else 'FAIL'}: observed {t['observed']}{t['unit']}, required {t['operator']} {t['limit']}{t['unit']}"
    for e in analysis["endpoints"][:10]:
        facts[f"endpoint[{e['name']}]"] = {k: e[k] for k in ("requests", "avg_ms", "p95_ms", "p99_ms", "max_ms", "error_pct")}
    for c, n in analysis["status_codes"].items():
        facts[f"status.{c}"] = n
    for i, f in enumerate(analysis["findings"]):
        facts[f"finding.{f['type']}"] = f["detail"]
    ts = analysis["timeseries"]
    if ts:
        step = max(len(ts) // 12, 1)
        facts["timeseries"] = [{k: p[k] for k in ("t", "vus", "rps", "avg_ms", "p95_ms", "error_pct")} for p in ts[::step]]
    return facts


def _extract_json(text: str) -> dict[str, Any]:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1])


def _call_llm(settings: Settings, prompt: str, client: httpx.Client) -> str:
    if settings.llm_provider == "anthropic":
        url = ("https://api.anthropic.com/v1/messages" if "openai.com" in settings.llm_base_url
               else settings.llm_base_url.rstrip("/") + "/messages")
        r = client.post(url,
                        headers={"x-api-key": settings.llm_api_key, "anthropic-version": "2023-06-01"},
                        json={"model": settings.llm_model, "max_tokens": 1500, "system": SYSTEM_PROMPT,
                              "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        return "".join(b.get("text", "") for b in r.json()["content"])
    r = client.post(settings.llm_base_url.rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                    json={"model": settings.llm_model, "temperature": 0.2,
                          "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                                       {"role": "user", "content": prompt}]})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def generate_insights(analysis: dict[str, Any], settings: Settings, client: httpx.Client | None = None) -> dict[str, Any]:
    if not is_configured(settings):
        raise RuntimeError("AI insights are not configured. Set LLM_API_KEY in the server environment.")
    facts = build_facts(analysis)
    own = client is None
    client = client or httpx.Client(timeout=60)
    try:
        raw = _call_llm(settings, "FACTS:\n" + json.dumps(facts, indent=1), client)
    finally:
        if own:
            client.close()
    try:
        data = _extract_json(raw)
    except (ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError("The AI model returned an unreadable response") from exc
    kept, dropped = [], 0
    for ins in data.get("insights", []):
        ev = [e for e in ins.get("evidence", []) if e in facts]
        if ev and ins.get("title"):
            kept.append({"title": str(ins["title"]), "explanation": str(ins.get("explanation", "")),
                         "suggestion": str(ins.get("suggestion", "")), "evidence": ev,
                         "evidence_values": {e: facts[e] for e in ev}})
        else:
            dropped += 1
    return {"summary": str(data.get("summary", "")), "insights": kept, "dropped_unsupported": dropped,
            "model": settings.llm_model}
