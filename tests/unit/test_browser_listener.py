"""The browser harness must never use another process's service."""

import os
import socket

import pytest


@pytest.mark.parametrize("wrong", ["port", "host"])
def test_listener_mismatch_stops_before_database_start(tmp_path, monkeypatch, wrong):
    from scripts import serve

    monkeypatch.setattr(serve, "HOME", tmp_path)
    monkeypatch.setattr(serve, "cluster", lambda: pytest.fail("unexpected DB startup"))
    monkeypatch.setenv("COACH_CONTAINER", "1" if wrong == "host" else "0")
    monkeypatch.setenv("COACH_SHOWCASE", "1")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        monkeypatch.setenv("COACH_PORT", str(0 if wrong == "port" else port))
        descriptor = os.dup(listener.fileno())
        monkeypatch.setenv("COACH_TEST_LISTENER", str(descriptor))
        with pytest.raises(RuntimeError, match="Unexpected browser test listener"):
            serve.main()
        assert "COACH_TEST_LISTENER" not in os.environ
        with pytest.raises(OSError):
            os.fstat(descriptor)
