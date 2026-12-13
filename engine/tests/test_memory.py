import os
import time

from jarvis.memory.store import MemoryStore, prune_trajectories


def test_remember_and_recall(tmp_path):
    m = MemoryStore(tmp_path / "memory.db")
    m.remember("music app", "Spotify")
    m.remember("browser", "Edge")
    assert m.all() == {"browser": "Edge", "music app": "Spotify"}


def test_remember_overwrites_and_normalises_keys(tmp_path):
    m = MemoryStore(tmp_path / "memory.db")
    m.remember("Music App", "Spotify")
    m.remember("  music app ", "YouTube Music")
    assert m.all() == {"music app": "YouTube Music"}


def test_forget(tmp_path):
    m = MemoryStore(tmp_path / "memory.db")
    m.remember("browser", "Edge")
    assert m.forget("Browser") is True
    assert m.forget("browser") is False
    assert m.all() == {}


def test_persists_across_instances(tmp_path):
    MemoryStore(tmp_path / "memory.db").remember("name", "Dev")
    assert MemoryStore(tmp_path / "memory.db").all() == {"name": "Dev"}


def test_refuses_secrets(tmp_path):
    m = MemoryStore(tmp_path / "memory.db")
    for key, value in [("password", "hunter2"), ("bank pin", "1234"), ("card", "4111 1111 1111 1111")]:
        try:
            m.remember(key, value)
        except ValueError:
            continue
        raise AssertionError(f"stored a secret: {key}")
    assert m.all() == {}


def test_context_line(tmp_path):
    m = MemoryStore(tmp_path / "memory.db")
    assert m.context_line() == ""
    m.remember("music app", "Spotify")
    assert m.context_line() == "Remembered about the user: music app: Spotify"


def test_limits_size(tmp_path):
    m = MemoryStore(tmp_path / "memory.db")
    try:
        m.remember("k", "x" * 1000)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted an oversized value")


def test_prune_trajectories(tmp_path):
    old = tmp_path / "20250101-000000"
    new = tmp_path / "20261213-000000"
    for d in (old, new):
        d.mkdir()
        (d / "events.jsonl").write_text("{}")
    past = time.time() - 30 * 86400
    os.utime(old, (past, past))
    removed = prune_trajectories(tmp_path, keep_days=14)
    assert removed == 1
    assert not old.exists() and new.exists()
