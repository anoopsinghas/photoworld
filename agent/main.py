"""PhotoWorld menu-bar agent (macOS).

Entry point for the LaunchAgent. Wraps the folder watcher (`agent.watcher`)
inside a `rumps` app so the user has a persistent menu-bar icon with:

    • dynamic status line ("Synced • 24 photos" / "Uploading 3…" / "Paused")
    • Choose folder…  → NSOpenPanel
    • Pause / Resume
    • Open PhotoWorld…
    • Preferences…    → edit server URL + token
    • Quit
"""

from __future__ import annotations

import logging
import subprocess
import threading
import webbrowser
from pathlib import Path

import rumps

from . import config, state
from .watcher import Agent

log = logging.getLogger("photoworld.agent")

REFRESH_SECS = 2.0


class PhotoWorldApp(rumps.App):
    def __init__(self):
        super().__init__("PhotoWorld", title="⏳ PhotoWorld", quit_button=None)
        self.menu = [
            "Status: starting…",
            None,
            "Choose folder…",
            "Pause",
            "Open PhotoWorld…",
            "Preferences…",
            None,
            "Quit",
        ]
        self._paused = False
        self._agent: Agent | None = None
        self._cfg: config.Config | None = None
        self._start_lock = threading.Lock()
        self._boot()

    # ---- lifecycle ----

    def _boot(self) -> None:
        try:
            self._cfg = config.load()
        except FileNotFoundError:
            rumps.alert(
                "PhotoWorld — first-run setup",
                "No config found. Open Preferences to set the server URL and token, "
                "then choose a folder to sync.",
            )
            return
        self._start_agent()

    def _start_agent(self) -> None:
        with self._start_lock:
            if self._agent is not None:
                self._agent.stop()
                self._agent = None
            assert self._cfg is not None
            try:
                agent = Agent(self._cfg.server_url, self._cfg.token, self._cfg.watch_folder)
                agent.start()
            except Exception as e:
                log.exception("agent failed to start")
                self.menu["Status: starting…"].title = f"Status: error — {e}"
                self.title = "⚠️ PhotoWorld"
                return
            self._agent = agent

    # ---- status refresh ----

    @rumps.timer(REFRESH_SECS)
    def refresh(self, _):
        if self._agent is None:
            return
        try:
            with state.connect() as c:
                counts = state.counts_by_status(c)
        except Exception:
            return
        done = counts.get("done", 0)
        uploading = counts.get("uploading", 0) + counts.get("hashing", 0)
        failed = counts.get("failed", 0)
        if self._paused:
            status_line = f"Status: Paused • {done} synced"
            self.title = "⏸ PhotoWorld"
        elif uploading:
            status_line = f"Status: Uploading {uploading}…"
            self.title = "⇡ PhotoWorld"
        elif failed:
            status_line = f"Status: {done} synced, {failed} failed"
            self.title = "⚠️ PhotoWorld"
        else:
            status_line = f"Status: Synced • {done} photos"
            self.title = "✓ PhotoWorld"
        # rumps replaces the first menu item by original title, so rewrite explicitly
        for key in self.menu:
            if key.startswith("Status:"):
                self.menu[key].title = status_line
                break

    # ---- menu handlers ----

    @rumps.clicked("Choose folder…")
    def _choose_folder(self, _):
        # Use AppleScript to open a folder picker — avoids a pyobjc dependency.
        script = 'POSIX path of (choose folder with prompt "Pick a PhotoWorld sync folder")'
        try:
            out = subprocess.check_output(["osascript", "-e", script], text=True).strip()
        except subprocess.CalledProcessError:
            return  # user cancelled
        if not out:
            return
        assert self._cfg is not None
        self._cfg.watch_folder = Path(out)
        config.save(self._cfg)
        self._start_agent()

    @rumps.clicked("Pause")
    def _pause(self, sender):
        if self._agent is None:
            return
        if self._paused:
            self._agent.resume()
            sender.title = "Pause"
            self._paused = False
        else:
            self._agent.pause()
            sender.title = "Resume"
            self._paused = True

    @rumps.clicked("Open PhotoWorld…")
    def _open_web(self, _):
        if self._cfg:
            webbrowser.open(self._cfg.server_url)

    @rumps.clicked("Preferences…")
    def _prefs(self, _):
        cfg = self._cfg or config.Config(server_url="", token="", watch_folder=Path.home())
        window = rumps.Window(
            title="PhotoWorld preferences",
            message="Server URL and access token.",
            default_text=f"{cfg.server_url}\n{cfg.token}",
            ok="Save",
            cancel="Cancel",
            dimensions=(320, 80),
        )
        response = window.run()
        if not response.clicked:
            return
        lines = [ln.strip() for ln in response.text.strip().splitlines()]
        if len(lines) < 2 or not lines[0] or not lines[1]:
            rumps.alert("Two lines required: server URL, then token.")
            return
        cfg.server_url = lines[0].rstrip("/")
        cfg.token = lines[1]
        config.save(cfg)
        self._cfg = cfg
        self._start_agent()

    @rumps.clicked("Quit")
    def _quit(self, _):
        if self._agent is not None:
            self._agent.stop()
        rumps.quit_application()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        filename=Path.home() / "Library" / "Logs" / "photoworld-agent.log",
    )
    PhotoWorldApp().run()


if __name__ == "__main__":
    main()
