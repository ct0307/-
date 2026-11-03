"""快照发布与读取必须以一致的身份和对象完成。"""
import inspect
import sys
import threading

import numpy as np

from app.services.rag.snapshot import RetrievalSnapshot, SnapshotStore


def snapshot(revision):
    return RetrievalSnapshot(revision, (), None, (), (), np.empty((0, 0)))


def test_concurrent_replacement_never_returns_a_different_revision():
    store = SnapshotStore()
    store.get("revision-1", lambda: snapshot(1))
    paused = threading.Event()
    release = threading.Event()
    writer_done = threading.Event()
    results = {}
    errors = []
    source, start = inspect.getsourcelines(SnapshotStore.get)
    check_line = next(start + index for index, line in enumerate(source)
                      if "if current is not None and self._identity == identity:" in line)

    def trace(frame, event, _value):
        if (event == "line" and frame.f_code is SnapshotStore.get.__code__
                and frame.f_lineno == check_line and not paused.is_set()):
            paused.set()
            if not release.wait(5):
                raise TimeoutError("快照读取线程等待超时")
        return trace

    def read():
        sys.settrace(trace)
        try:
            results["reader"] = store.get("revision-2", lambda: snapshot(2)).revision
        except BaseException as error:
            errors.append(error)
        finally:
            sys.settrace(None)

    def write():
        try:
            results["writer"] = store.get("revision-2", lambda: snapshot(2)).revision
        except BaseException as error:
            errors.append(error)
        finally:
            writer_done.set()

    reader = threading.Thread(target=read)
    writer = threading.Thread(target=write)
    reader.start()
    try:
        assert paused.wait(5)
        writer.start()
        # 旧实现允许写线程先发布；正确实现会用同一把锁串行化。
        writer_done.wait(0.3)
    finally:
        release.set()
        reader.join(5)
        if writer.ident is not None:
            writer.join(5)
    assert not reader.is_alive() and not writer.is_alive()
    assert not errors
    assert results == {"reader": 2, "writer": 2}


def test_concurrent_same_identity_builds_only_once():
    store = SnapshotStore()
    ready = threading.Barrier(4)
    builds = []
    returned = []

    def build():
        builds.append(1)
        return snapshot(3)

    def read():
        ready.wait(timeout=5)
        returned.append(store.get("revision-3", build))

    workers = [threading.Thread(target=read) for _ in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(5)
    assert all(not worker.is_alive() for worker in workers)
    assert len(builds) == 1
    assert len(returned) == 4 and all(item is returned[0] for item in returned)


def test_cached_lookup_only_returns_matching_identity_and_honors_clear():
    store = SnapshotStore()
    assert store.get_if_present("revision-4") is None
    built = store.get("revision-4", lambda: snapshot(4))
    assert store.get_if_present("revision-4") is built
    assert store.get_if_present("revision-5") is None
    store.clear()
    assert store.get_if_present("revision-4") is None
