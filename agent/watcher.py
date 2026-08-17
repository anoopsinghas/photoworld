"""Folder watcher + reconciliation walk.

Two things run in the background:

    1. An initial reconciliation walk of the watched folder — every file
       that isn't already in the state DB as `done` gets enqueued for hashing.
    2. A watchdog `Observer` (FSEvents on macOS) that reacts to
       created/modified events and enqueues them.

A "stability poller" thread guards each enqueued path: we only hand a file to
the uploader once its size + mtime have been unchanged for STABILITY_SECS.
This avoids racing a Finder copy or an rsync stream.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from . import state
from .uploader import UploadError, sha256_of_file, upload

log = logging.getLogger("photoworld.agent")

STABILITY_SECS = 5.0
STABILITY_POLL = 1.0
IGNORE_PREFIXES = ("._", ".")
IGNORE_SUFFIXES = (".tmp", ".download", ".part", ".crdownload")
IGNORE_NAMES = {".DS_Store"}
UPLOAD_CONCURRENCY = 2


def _should_ignore(path: Path) -> bool:
    name = path.name
    if name in IGNORE_NAMES:
        return True
    if name.startswith("._"):
        return True
    for suf in IGNORE_SUFFIXES:
        if name.endswith(suf):
            return True
    return False


def _is_stable(path: Path) -> bool:
    """Return True once size + mtime have been unchanged for STABILITY_SECS."""
    try:
        st1 = path.stat()
    except FileNotFoundError:
        return False
    time.sleep(STABILITY_SECS)
    try:
        st2 = path.stat()
    except FileNotFoundError:
        return False
    return st1.st_size == st2.st_size and st1.st_mtime == st2.st_mtime


class _EventHandler(FileSystemEventHandler):
    def __init__(self, enqueue: Callable[[Path], None]):
        self._enqueue = enqueue

    def on_created(self, event):
        if not event.is_directory:
            self._enqueue(Path(event.src_path))

    def on_modified(self, event):
        if not event.is_directory:
            self._enqueue(Path(event.src_path))

    def on_moved(self, event):
        if not event.is_directory:
            self._enqueue(Path(event.dest_path))


class Agent:
    """Owns the state DB connection, the work queue, and the worker pool."""

    def __init__(self, server_url: str, token: str, watch_folder: Path,
                 state_path: Path | None = None):
        self.server_url = server_url
        self.token = token
        self.watch_folder = watch_folder.expanduser().resolve()
        state.init(state_path)
        self._state_path = state_path
        self._queue: queue.Queue[Path] = queue.Queue()
        self._pool = ThreadPoolExecutor(max_workers=UPLOAD_CONCURRENCY, thread_name_prefix="pw-uploader")
        self._observer: Observer | None = None
        self._pump: threading.Thread | None = None
        self._paused = threading.Event()
        self._stop = threading.Event()
        self._seen_recent: dict[str, float] = {}   # path -> last enqueue time (dedup burst events)

    # ---- lifecycle ----

    def start(self) -> None:
        if not self.watch_folder.is_dir():
            raise RuntimeError(f"watch folder does not exist: {self.watch_folder}")
        # Initial reconciliation walk on a worker so start() doesn't block.
        threading.Thread(target=self._walk_folder, daemon=True, name="pw-walk").start()

        handler = _EventHandler(self._enqueue)
        obs = Observer()
        obs.schedule(handler, str(self.watch_folder), recursive=True)
        obs.start()
        self._observer = obs

        self._pump = threading.Thread(target=self._pump_loop, daemon=True, name="pw-pump")
        self._pump.start()
        log.info("agent started; watching %s", self.watch_folder)

    def stop(self) -> None:
        self._stop.set()
        if self._observer:
            self._observer.stop()
            self._observer.join(timeout=5)
        self._pool.shutdown(wait=False, cancel_futures=True)
        log.info("agent stopped")

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    # ---- queue plumbing ----

    def _enqueue(self, path: Path) -> None:
        if _should_ignore(path):
            return
        try:
            path = path.resolve()
        except (OSError, RuntimeError):
            return
        # Drop rapid duplicate events for the same path within 1s
        now = time.monotonic()
        last = self._seen_recent.get(str(path), 0.0)
        if now - last < 1.0:
            return
        self._seen_recent[str(path)] = now
        self._queue.put(path)

    def _walk_folder(self) -> None:
        for root, dirs, files in os.walk(self.watch_folder):
            for name in files:
                p = Path(root) / name
                if not _should_ignore(p):
                    self._queue.put(p.resolve())

    def _pump_loop(self) -> None:
        while not self._stop.is_set():
            if self._paused.is_set():
                time.sleep(0.5)
                continue
            try:
                path = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            self._pool.submit(self._process, path)

    # ---- per-file pipeline ----

    def _process(self, path: Path) -> None:
        try:
            if not path.is_file():
                return
            if not _is_stable(path):
                # Not settled yet — put it back to try again shortly
                time.sleep(STABILITY_POLL)
                self._queue.put(path)
                return

            st = path.stat()
            with state.connect(self._state_path) as conn:
                existing = state.get(conn, str(path))
                if existing and existing["status"] in ("done", "skipped") \
                        and existing["size"] == st.st_size \
                        and abs(existing["mtime"] - st.st_mtime) < 1e-6:
                    return   # already handled and unchanged
                state.upsert(conn, str(path), st.st_ino, st.st_size, st.st_mtime, status="hashing")

            sha = sha256_of_file(path)

            with state.connect(self._state_path) as conn:
                state.set_status(conn, str(path), "uploading", sha256=sha)

            rel = str(path.relative_to(self.watch_folder))
            try:
                res = upload(self.server_url, self.token, path, rel_path=rel, sha256=sha)
            except UploadError as e:
                log.exception("upload failed for %s", path)
                with state.connect(self._state_path) as conn:
                    state.set_status(conn, str(path), "failed", last_error=str(e))
                return

            final_status = "skipped" if res.status == "exists" else "done"
            with state.connect(self._state_path) as conn:
                state.set_status(conn, str(path), final_status,
                                 sha256=sha, server_id=res.photo_id)
            log.info("%s: %s (photo_id=%s)", path.name, final_status, res.photo_id)
        except Exception as e:
            log.exception("unhandled error processing %s: %s", path, e)


# --- CLI runner (dev): run the watcher without menu-bar UI ---

def _cli() -> int:
    import argparse
    import signal
    from .config import load

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(description="Run the PhotoWorld watch/upload agent (CLI)")
    p.add_argument("--folder", type=Path, help="override watch folder from config")
    args = p.parse_args()
    cfg = load()
    folder = args.folder or cfg.watch_folder
    agent = Agent(cfg.server_url, cfg.token, folder)
    agent.start()

    stop_evt = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop_evt.set())
    signal.signal(signal.SIGTERM, lambda *_: stop_evt.set())
    log.info("Ctrl-C to stop.")
    stop_evt.wait()
    agent.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
