import pytest

from orszem.domain.incidents import Action, MonitorState, evaluate


def test_failures_below_threshold_keep_status_and_do_nothing() -> None:
    transition = evaluate(MonitorState("up", 0), ok=False, failure_threshold=3)
    assert (transition.status, transition.consecutive_failures) == ("up", 1)
    assert transition.action is Action.NONE


def test_reaching_threshold_goes_down_and_opens_incident() -> None:
    transition = evaluate(MonitorState("up", 2), ok=False, failure_threshold=3)
    assert (transition.status, transition.consecutive_failures) == ("down", 3)
    assert transition.action is Action.OPEN_INCIDENT


def test_unknown_monitor_can_go_down_directly() -> None:
    transition = evaluate(MonitorState("unknown", 0), ok=False, failure_threshold=1)
    assert transition.status == "down"
    assert transition.action is Action.OPEN_INCIDENT


def test_already_down_does_not_open_second_incident() -> None:
    transition = evaluate(MonitorState("down", 3), ok=False, failure_threshold=3)
    assert (transition.status, transition.consecutive_failures) == ("down", 4)
    assert transition.action is Action.NONE


def test_recovery_from_down_resolves_incident_and_resets_counter() -> None:
    transition = evaluate(MonitorState("down", 7), ok=True, failure_threshold=3)
    assert (transition.status, transition.consecutive_failures) == ("up", 0)
    assert transition.action is Action.RESOLVE_INCIDENT


@pytest.mark.parametrize("status", ["unknown", "up"])
def test_success_when_not_down_needs_no_action(status: str) -> None:
    transition = evaluate(MonitorState(status, 2), ok=True, failure_threshold=3)
    assert (transition.status, transition.consecutive_failures) == ("up", 0)
    assert transition.action is Action.NONE


def test_full_outage_cycle_opens_and_resolves_exactly_once() -> None:
    state = MonitorState("unknown", 0)
    actions = []
    for ok in [True, False, False, False, False, True, True]:
        transition = evaluate(state, ok, failure_threshold=3)
        actions.append(transition.action)
        state = MonitorState(transition.status, transition.consecutive_failures)
    assert actions.count(Action.OPEN_INCIDENT) == 1
    assert actions.count(Action.RESOLVE_INCIDENT) == 1
    assert actions.index(Action.OPEN_INCIDENT) == 3
    assert actions.index(Action.RESOLVE_INCIDENT) == 5
