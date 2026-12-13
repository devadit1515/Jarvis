import threading

import pytest

from jarvis.safety.control import AgentControl, ControlState, TaskCancelled, TaskPaused


def test_starts_idle():
    c = AgentControl()
    assert c.state is ControlState.IDLE


def test_begin_task_runs():
    c = AgentControl()
    c.begin_task()
    assert c.state is ControlState.RUNNING
    c.check()  # does not raise


def test_user_input_while_running_pauses():
    c = AgentControl()
    c.begin_task()
    c.on_user_input("mouse")
    assert c.state is ControlState.PAUSED
    assert c.pause_reason == "takeover"
    with pytest.raises(TaskPaused):
        c.check()


def test_user_input_while_idle_is_ignored():
    c = AgentControl()
    c.on_user_input("keyboard")
    assert c.state is ControlState.IDLE


def test_resume_after_pause():
    c = AgentControl()
    c.begin_task()
    c.on_user_input("mouse")
    c.resume()
    assert c.state is ControlState.RUNNING
    c.check()


def test_resume_when_not_paused_is_noop():
    c = AgentControl()
    c.resume()
    assert c.state is ControlState.IDLE


def test_kill_cancels_and_returns_to_idle():
    c = AgentControl()
    c.begin_task()
    token = c.token
    c.kill()
    assert c.state is ControlState.IDLE
    assert token.cancelled
    with pytest.raises(TaskCancelled):
        token.check()


def test_kill_while_paused():
    c = AgentControl()
    c.begin_task()
    c.on_user_input("mouse")
    c.kill()
    assert c.state is ControlState.IDLE
    with pytest.raises(TaskCancelled):
        c.check()


def test_new_task_gets_fresh_token():
    c = AgentControl()
    c.begin_task()
    old = c.token
    c.kill()
    c.begin_task()
    assert c.token is not old
    assert not c.token.cancelled
    c.check()


def test_interrupt_event_set_on_pause_and_kill():
    c = AgentControl()
    c.begin_task()
    assert not c.interrupted.is_set()
    c.on_user_input("mouse")
    assert c.interrupted.is_set()
    c.resume()
    assert not c.interrupted.is_set()
    c.kill()
    assert c.interrupted.is_set()


def test_listeners_notified_of_state_changes():
    seen = []
    c = AgentControl()
    c.add_listener(lambda state, reason: seen.append((state, reason)))
    c.begin_task()
    c.on_user_input("keyboard")
    c.resume()
    c.end_task()
    assert [s for s, _ in seen] == [
        ControlState.RUNNING,
        ControlState.PAUSED,
        ControlState.RUNNING,
        ControlState.IDLE,
    ]


def test_wait_until_running_unblocks_on_resume():
    c = AgentControl()
    c.begin_task()
    c.on_user_input("mouse")
    result = {}

    def waiter():
        result["ok"] = c.wait_until_running(timeout=2)

    t = threading.Thread(target=waiter)
    t.start()
    c.resume()
    t.join(2)
    assert result["ok"] is True


def test_wait_until_running_raises_if_killed():
    c = AgentControl()
    c.begin_task()
    c.on_user_input("mouse")
    errors = []

    def waiter():
        try:
            c.wait_until_running(timeout=2)
        except TaskCancelled as e:
            errors.append(e)

    t = threading.Thread(target=waiter)
    t.start()
    c.kill()
    t.join(2)
    assert errors


def test_suppressed_user_input_does_not_pause():
    # while the user is answering an on-screen card, clicking it must not count as takeover
    c = AgentControl()
    c.begin_task()
    with c.user_input_expected():
        c.on_user_input("mouse")
    assert c.state is ControlState.RUNNING
    c.on_user_input("mouse")
    assert c.state is ControlState.PAUSED


def test_resume_without_owner_goes_idle():
    c = AgentControl()
    c.begin_task()
    c.on_user_input("mouse")
    c.release()  # the action that owned the task is gone
    c.resume()
    assert c.state is ControlState.IDLE


def test_resume_with_owner_goes_running():
    c = AgentControl()
    c.begin_task()
    c.on_user_input("mouse")
    c.resume()
    assert c.state is ControlState.RUNNING


def test_kill_switch_locks_out_until_resume():
    c = AgentControl()
    c.begin_task()
    c.kill()
    assert c.locked_out
    c.resume()
    assert not c.locked_out


def test_internal_kill_does_not_lock_out():
    c = AgentControl()
    c.begin_task()
    c.kill(lockout=False)
    assert not c.locked_out


def test_captured_token_stays_cancelled_after_new_task():
    c = AgentControl()
    old = c.begin_task()
    c.kill()
    c.begin_task()
    with pytest.raises(TaskCancelled):
        c.check(old)
    c.check()  # new task is fine
