# PhotoWorld Mac Agent

Watches a local folder and syncs new files directly to OCI Object Storage via
presigned PUT URLs minted by the PhotoWorld server. The server never sees the
bytes — it only mints URLs and records what was uploaded.

## Install

From the project root:

```bash
.venv/bin/pip install -r agent/requirements.txt
```

Create the config file (mode `0600`):

```bash
mkdir -p ~/.config/photoworld
cat > ~/.config/photoworld/config.json <<'JSON'
{
  "server_url": "https://your-photoworld-host",
  "token": "<same value as PHOTOWORLD_TOKEN on the server>",
  "watch_folder": "~/Pictures/PhotoWorld"
}
JSON
chmod 600 ~/.config/photoworld/config.json
```

## Run once (dev)

```bash
PYTHONPATH=. .venv/bin/python -m agent.main
```

A menu-bar icon should appear. Right-click it to pick a folder, pause, or edit
preferences. Logs go to `~/Library/Logs/photoworld-agent.log`.

To iterate on the pipeline without the menu-bar UI, run the plain watcher:

```bash
PYTHONPATH=. .venv/bin/python -m agent.watcher
```

## Auto-start via launchd

Copy the plist template and substitute the absolute project path:

```bash
PROJECT_DIR="$(pwd)"
sed "s|{{PROJECT_DIR}}|$PROJECT_DIR|g" agent/com.photoworld.agent.plist \
  > ~/Library/LaunchAgents/com.photoworld.agent.plist
launchctl load ~/Library/LaunchAgents/com.photoworld.agent.plist
```

To stop / reload:

```bash
launchctl unload ~/Library/LaunchAgents/com.photoworld.agent.plist
launchctl load   ~/Library/LaunchAgents/com.photoworld.agent.plist
```

## Full Disk Access (TCC)

Watching `~/Pictures`, `~/Documents`, or anything under the Photos library
requires macOS **Full Disk Access** for the Python binary running the agent
(`.venv/bin/python`).

1. Open **System Settings → Privacy & Security → Full Disk Access**.
2. Click `+`, navigate to `.venv/bin/python`, add it.
3. Toggle it on. Restart the agent.

If FDA isn't granted, `FSEventsObserver` will silently miss events for
protected paths — the reconciliation walk still works, but new-file syncing
won't be live.

## What NOT to watch

- The Photos.app library bundle (`Photos Library.photoslibrary`). Files inside
  it are managed by Photos.app and rewritten in place. Instead, export or drop
  photos into a plain folder and point the agent at that.
- iCloud Drive folders where files may be evicted to the cloud. Downloaded
  stubs have `.icloud` suffixes and no bytes; the stability poller will keep
  requeuing them.

## Local dev against a fake server

Run the server in fake mode from the project root:

```bash
PHOTOWORLD_FAKE_STORAGE=1 PHOTOWORLD_TOKEN=devtoken \
  .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8811
```

Then point the agent at it via env vars (skips the config file):

```bash
PHOTOWORLD_SERVER_URL=http://127.0.0.1:8811 \
PHOTOWORLD_TOKEN=devtoken \
PHOTOWORLD_WATCH_FOLDER=/tmp/pw-watch \
PYTHONPATH=. .venv/bin/python -m agent.watcher
```

Drop files into `/tmp/pw-watch` and refresh `http://127.0.0.1:8811/`.

## State DB

`~/Library/Application Support/PhotoWorld/state.db` — SQLite index of every
file the agent has seen. Statuses: `new`, `hashing`, `uploading`, `done`,
`skipped`, `failed`. Delete this file to force a full re-scan.
