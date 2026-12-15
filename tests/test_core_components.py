from datetime import datetime, timedelta, timezone

import pytest

from jarvis.core.command_engine import Command, CommandEngine, CommandResult
from jarvis.core.event_bus import EventBus
from jarvis.core.events import Event
from jarvis.core.guardian import GuardianMonitor
from jarvis.core.policy import AccessLevel, Principal


def test_event_bus_dispatch_and_unsubscribe():
    bus = EventBus()
    received = []
    unsubscribe = bus.subscribe("demo", received.append)

    assert bus.publish(Event("demo", {"value": 7})) == 1
    assert received[0].payload["value"] == 7

    unsubscribe()
    assert bus.publish(Event("demo")) == 0


def test_event_payload_is_deeply_copied_and_read_only():
    source = {"nested": {"items": [1, 2]}}
    event = Event("demo", source)

    source["nested"]["items"].append(3)
    assert event.payload["nested"]["items"] == (1, 2)

    with pytest.raises(TypeError):
        event.payload["new"] = "value"
    with pytest.raises(TypeError):
        event.payload["nested"]["new"] = "value"
    with pytest.raises(AttributeError):
        event.payload["nested"]["items"].append(3)


def test_event_payload_copies_mutable_binary_leaves():
    source = bytearray(b"original")
    event = Event("demo", {"data": source})

    source[0] = ord("X")

    assert event.payload["data"] == b"original"
    assert isinstance(event.payload["data"], bytes)


def test_event_payload_copies_memoryview_leaves():
    source = bytearray(b"original")
    event = Event("demo", {"data": memoryview(source)})

    source[0] = ord("X")

    assert event.payload["data"] == b"original"
    assert isinstance(event.payload["data"], bytes)


def test_event_payload_rejects_unsupported_opaque_leaves():
    class MutablePayload:
        pass

    with pytest.raises(TypeError, match="unsupported mutable or opaque"):
        Event("demo", {"data": MutablePayload()})


def test_event_bus_wildcard_subscription():
    bus = EventBus()
    received = []
    bus.subscribe("*", received.append)

    assert bus.publish(Event("system.ready")) == 1
    assert received[0].name == "system.ready"


def test_command_engine_only_runs_registered_commands():
    engine = CommandEngine()
    assert engine.execute("status").ok
    assert not engine.execute("not-a-command").ok
    assert not engine.execute("status anything").ok
    assert engine.execute("exit").should_exit


def test_command_requires_an_explicit_access_level():
    with pytest.raises(TypeError):
        Command("unclassified", "Missing access policy", lambda: CommandResult(True, "bad"))


def test_time_command_uses_injected_timezone_aware_clock():
    engine = CommandEngine(clock=lambda: datetime(
        2026, 11, 17, 11, 30, tzinfo=timezone(timedelta(hours=2))
    ))

    result = engine.execute("time")

    assert result.ok
    assert result.message == "2026-11-17T11:30:00+02:00"
    assert "time: Show local system time" in engine.execute("help").message


def test_time_command_rejects_naive_clock_values():
    engine = CommandEngine(clock=lambda: datetime(2026, 11, 17, 11, 30))

    result = engine.execute("time")

    assert not result.ok
    assert "timezone-aware" in result.message


def test_command_registration_rejects_duplicates():
    engine = CommandEngine()
    try:
        engine.register(Command("status", "duplicate", lambda: CommandResult(True, "bad"), AccessLevel.PUBLIC))
    except ValueError:
        pass
    else:
        raise AssertionError("duplicate command should be rejected")


def test_owner_only_command_is_denied_by_default():
    engine = CommandEngine()
    engine.register(Command(
        "private", "Owner-only test command",
        lambda: CommandResult(True, "private result"),
        AccessLevel.OWNER_ONLY,
    ))

    assert engine.execute("private").message == "Permission denied"
    assert engine.execute("private", Principal("owner-1", True)).message == "private result"


def test_anonymous_principal_cannot_claim_owner_access():
    engine = CommandEngine()
    engine.register(Command(
        "private", "Owner-only test command",
        lambda: CommandResult(True, "private result"),
        AccessLevel.OWNER_ONLY,
    ))

    assert engine.execute("private", Principal()).message == "Permission denied"


def test_guardian_emits_failure_after_threshold_and_recovery():
    bus = EventBus()
    events = []
    bus.subscribe("*", events.append)
    healthy = {"value": False}
    guardian = GuardianMonitor(bus, failure_threshold=2)
    guardian.register_check("sample", lambda: healthy["value"])

    assert guardian.run_once()[0].consecutive_failures == 1
    assert guardian.run_once()[0].consecutive_failures == 2
    assert sum(event.name == "guardian.check_failed" for event in events) == 1
    assert guardian.run_once()[0].consecutive_failures == 3
    assert sum(event.name == "guardian.check_failed" for event in events) == 1

    healthy["value"] = True
    assert guardian.run_once()[0].consecutive_failures == 0
    assert events[-1].name == "guardian.check_recovered"


def test_secret_owner_only_requires_owner_and_explicit_secret_authorization():
    engine = CommandEngine()
    engine.register(Command(
        "secret", "Secret-mode test command",
        lambda: CommandResult(True, "secret result"),
        AccessLevel.SECRET_OWNER_ONLY,
    ))

    assert engine.execute("secret").message == "Permission denied"
    assert engine.execute("secret", Principal("owner-1", True)).message == "Permission denied"
    assert engine.execute(
        "secret", Principal("owner-1", True, secret_mode_authorized=True)
    ).message == "secret result"


def test_secret_authorization_does_not_grant_access_to_anonymous_principal():
    engine = CommandEngine()
    engine.register(Command(
        "secret", "Secret-mode test command",
        lambda: CommandResult(True, "secret result"),
        AccessLevel.SECRET_OWNER_ONLY,
    ))

    actor = Principal("anonymous", True, secret_mode_authorized=True)
    assert engine.execute("secret", actor).message == "Permission denied"
