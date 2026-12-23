"""systemd가 실패한 작업을 알리는 `ml.unit_failed`(강제 종료처럼 작업이 스스로 못 알리는 실패)."""

import pytest

from ml import alerts, unit_failed

NOW = 1_800_000_000.0


@pytest.fixture
def sent(monkeypatch):
    got: list[str] = []
    monkeypatch.setattr(unit_failed, "notifier_from_env", lambda *_: got.append)
    return got


def _run(tmp_path, unit="subway-ml-nightly", now=NOW, **monitor):
    environ = {f"MONITOR_{k.upper()}": v for k, v in monitor.items()}
    return unit_failed.run(unit, tmp_path, environ, env_file=None, now=now)


def test_a_job_killed_for_memory_is_told(tmp_path, sent):
    _run(tmp_path, service_result="oom-kill", invocation_id="a1")
    assert len(sent) == 1
    assert "subway-ml-nightly" in sent[0] and "메모리" in sent[0]


def test_a_failure_the_job_already_told_is_not_repeated(tmp_path, sent, monkeypatch):
    told: list[str] = []
    monkeypatch.setattr(alerts, "notifier_from_env", lambda *_: told.append)
    monkeypatch.setattr(alerts, "TOLD_DIR", tmp_path)
    monkeypatch.setenv("INVOCATION_ID", "a1")
    assert alerts.run_with_alert("밤 작업", "subway-ml-nightly", None, lambda _: 1) == 1
    assert len(told) == 1
    _run(tmp_path, service_result="exit-code", invocation_id="a1")
    assert sent == []
    # 다음 실행이 알림 전에 죽으면(예: import 오류) 알린다
    _run(tmp_path, service_result="exit-code", invocation_id="a2")
    assert len(sent) == 1


def test_a_job_that_keeps_failing_is_told_once_in_six_hours(tmp_path, sent):
    # 깨우기는 10분마다 돈다. Render가 멈추면 알림이 쏟아진다.
    for i in range(5):
        _run(tmp_path, "subway-server-keepalive", now=NOW + 600 * i, service_result="exit-code")
    assert len(sent) == 1
    _run(tmp_path, "subway-ml-publish", now=NOW + 600, service_result="exit-code")
    assert len(sent) == 2  # 다른 작업은 따로 센다
    _run(tmp_path, "subway-server-keepalive", now=NOW + 6 * 3600, service_result="exit-code")
    assert len(sent) == 3


def test_without_a_webhook_nothing_breaks(tmp_path, monkeypatch):
    monkeypatch.setattr(unit_failed, "notifier_from_env", lambda *_: None)
    assert _run(tmp_path, service_result="signal") == 0
