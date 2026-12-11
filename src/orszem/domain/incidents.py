"""Incidens-állapotgép: tiszta függvény, I/O nélkül."""

from dataclasses import dataclass
from enum import Enum

STATUS_UNKNOWN = "unknown"
STATUS_UP = "up"
STATUS_DOWN = "down"


class Action(Enum):
    NONE = "none"
    OPEN_INCIDENT = "open_incident"
    RESOLVE_INCIDENT = "resolve_incident"


@dataclass(frozen=True)
class MonitorState:
    status: str
    consecutive_failures: int


@dataclass(frozen=True)
class Transition:
    status: str
    consecutive_failures: int
    action: Action


def evaluate(state: MonitorState, ok: bool, failure_threshold: int) -> Transition:
    """Egy ellenőrzés eredménye alapján megadja az új állapotot és a teendőt.

    - Sikeres ellenőrzés: `up`, a hibaszámláló nullázódik; ha eddig `down` volt, lezárjuk
      az incidenst.
    - Sikertelen ellenőrzés: a számláló nő; a küszöb elérésekor `down`, és pontosan egyszer
      nyitunk incidenst (már `down` állapotban nem nyitunk újat).
    """
    if ok:
        action = Action.RESOLVE_INCIDENT if state.status == STATUS_DOWN else Action.NONE
        return Transition(STATUS_UP, 0, action)

    failures = state.consecutive_failures + 1
    if failures >= failure_threshold:
        action = Action.NONE if state.status == STATUS_DOWN else Action.OPEN_INCIDENT
        return Transition(STATUS_DOWN, failures, action)
    return Transition(state.status, failures, Action.NONE)
