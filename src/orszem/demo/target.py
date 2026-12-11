"""Demo-cél: kapcsolható állapotú szolgáltatás, amit az Őrszem figyelhet."""

from fastapi import FastAPI, Response
from pydantic import BaseModel

app = FastAPI(title="orszem demo-target", docs_url=None, redoc_url=None)
_state = {"up": True}


class State(BaseModel):
    up: bool


@app.get("/")
def root(response: Response) -> dict[str, bool]:
    if not _state["up"]:
        response.status_code = 503
    return dict(_state)


@app.get("/state")
def get_state() -> State:
    return State(up=_state["up"])


@app.post("/state")
def set_state(state: State) -> State:
    _state["up"] = state.up
    return state


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
