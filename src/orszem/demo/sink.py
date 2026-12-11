"""Demo webhook-fogadó: memóriában tárolja a kapott eseményeket, hibázó módba kapcsolható."""

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

app = FastAPI(title="orszem webhook-sink", docs_url=None, redoc_url=None)
_hooks: list[dict[str, Any]] = []
_mode = {"fail": False}
MAX_STORED = 1000


class Mode(BaseModel):
    fail: bool


@app.post("/hooks")
async def receive(request: Request) -> dict[str, str]:
    if _mode["fail"]:
        raise HTTPException(status_code=500, detail="sink is in failing mode")
    _hooks.append({"event": request.headers.get("x-orszem-event"), "body": await request.json()})
    del _hooks[:-MAX_STORED]
    return {"status": "stored"}


@app.get("/hooks")
def list_hooks() -> list[dict[str, Any]]:
    return list(_hooks)


@app.delete("/hooks", status_code=204)
def clear_hooks() -> None:
    _hooks.clear()


@app.get("/mode")
def get_mode() -> Mode:
    return Mode(fail=_mode["fail"])


@app.post("/mode")
def set_mode(mode: Mode) -> Mode:
    _mode["fail"] = mode.fail
    return mode


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
