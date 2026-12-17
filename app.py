# -*- coding: utf-8 -*-
import os
import threading
from typing import Dict, Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import uvicorn

from generator_core import AccountGenerator, now_str

app = FastAPI(
    title="JXE Guest Generator API",
    version="1.0.0",
    description="Render-ready API for generating guest accounts via POST."
)

_MEMORY_ACCOUNTS: list[Dict[str, Any]] = []
_MEM_LOCK = threading.Lock()


def _store_in_memory(records: list[Dict[str, Any]]) -> None:
    if not records:
        return
    with _MEM_LOCK:
        existing_uids = {str(x.get("uid")) for x in _MEMORY_ACCOUNTS}
        for rec in records:
            uid = str(rec.get("uid", ""))
            if uid and uid not in existing_uids:
                _MEMORY_ACCOUNTS.append(rec)
                existing_uids.add(uid)


async def _extract_params(request: Request) -> Dict[str, Any]:
    params: Dict[str, Any] = dict(request.query_params)

    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        try:
            body = await request.json()
            if isinstance(body, dict):
                params.update(body)
        except Exception:
            pass
    elif "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
        try:
            form = await request.form()
            for k, v in form.items():
                params[k] = v
        except Exception:
            pass

    return params


def _normalize_inputs(raw: Dict[str, Any]) -> Dict[str, Any]:
    count_val = (
        raw.get("count")
        or raw.get("nuonect")
        or raw.get("num")
        or raw.get("amount")
        or 4
    )
    region_val = (
        raw.get("region")
        or raw.get("server")
        or "BD"
    )
    prefix_val = (
        raw.get("prefix")
        or raw.get("name")
        or "JXE"
    )
    active_raw = raw.get("active_mode", True)

    try:
        count = max(1, min(int(count_val), 20))
    except Exception:
        count = 4

    region = str(region_val).strip().upper() or "BD"
    prefix = str(prefix_val).strip() or "JXE"

    if isinstance(active_raw, bool):
        active_mode = active_raw
    else:
        active_mode = str(active_raw).strip().lower() not in ("0", "false", "no", "non-active", "nonactive")

    return {
        "count": count,
        "region": region,
        "prefix": prefix,
        "active_mode": active_mode,
    }


@app.get("/")
def health_check():
    return {
        "status": "ok",
        "service": "JXE Guest Generator API",
        "time": now_str(),
        "cached_accounts_count": len(_MEMORY_ACCOUNTS),
    }


@app.get("/accounts")
def list_accounts():
    with _MEM_LOCK:
        return {
            "count": len(_MEMORY_ACCOUNTS),
            "accounts": _MEMORY_ACCOUNTS,
        }


@app.api_route("/gen", methods=["POST", "GET"])
@app.api_route("/gen{extra_path:path}", methods=["POST", "GET"])
async def generate_endpoint(request: Request, extra_path: str = ""):
    raw_params = await _extract_params(request)

    if extra_path:
        cleaned = extra_path.lstrip("&?")
        for part in cleaned.split("&"):
            if "=" in part:
                k, v = part.split("=", 1)
                raw_params.setdefault(k.strip(), v.strip())

    cfg = _normalize_inputs(raw_params)
    logs: list[str] = []

    def _cb(msg: str):
        logs.append(msg)

    accounts = AccountGenerator.generate_batch(
        count=cfg["count"],
        region=cfg["region"],
        prefix=cfg["prefix"],
        active_mode=cfg["active_mode"],
        callback=_cb,
    )

    _store_in_memory(accounts)

    return JSONResponse(
        status_code=200,
        content={
            "success": len(accounts) > 0,
            "requested": cfg,
            "generated_count": len(accounts),
            "accounts": accounts,
            "logs": logs,
        },
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    uvicorn.run("app:app", host="0.0.0.0", port=port)
