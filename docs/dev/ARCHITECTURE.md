# SSBM Nucleus — Architecture Map

Use this map to find an owner and the interfaces between packages. Keep the
blueprint and gate tables current. [Documentation conventions](DOCUMENTATION.md)

## 1. The 30-second model

One Electron window runs a React frontend and starts a private Flask backend.
The window switches among Nucleus (mod library and m-ex projects), Tracker
(Slippi replay analysis and video), and Unlocked (game library and launcher).
The window uses HTTP for requests and Socket.IO for progress. The backend
invokes MexCLI, native renderers and Slippi Dolphin as child processes.

`app/` contains the desktop layers and pinned toolchain. `tools/` contains
development and build tools. The Cloudflare workers and mobile PWA in
`services/` deploy separately. See the [repository guide](../../CLAUDE.md).

## 2. Process model and startup

1. `electron/main.js` spawns the backend through `electron/runtime/backend.js` — dev: `venv` python running
   `backend/app.py`; prod: the PyInstaller exe `mex_backend` from
   `process.resourcesPath`. Packaged builds get feature-gate env vars (§7).
2. `app.py` picks a free port from 5000 and prints `BACKEND_PORT:<n>` to
   **both** stdout and stderr; Electron regex-matches it, waits until the port takes connections, and keeps
   an 80-line ring buffer of backend output for the `backend-diagnostics` IPC. `BACKEND_STAGE:<loading|library>`
   lines before it say how far the start is. No timeout ends a start: `runtime/backend-startup.js` shows a small
   window after 8 s and offers Keep waiting or Retry every 60 s. When the process ends instead,
   `runtime/backend-startup-report.js` names the cause (file missing, blocked, library, disk, data folder in use,
   port, error). Causes that can pass by themselves are retried once before the window reports them.
   If the backend dies after this point outside a quit, `runtime/backend.js` sends
   `backend:exited` to the window and records the exit in `backend-diagnostics`;
   `shared/ui/BackendStoppedScreen.jsx` covers the app and offers Restart
   (`app:relaunch`, a full relaunch, since the renderer holds the port and token).
3. Window load — dev: wait for Vite to write `frontend/.vite-port`, then
   `loadURL`; prod: `loadFile(frontend/dist/index.html)`.
4. React mounts; `FirstRunSetup` replaces the whole app until
   `GET /api/mex/setup/status` says setup is complete (ISO located, vanilla
   assets derived).
5. Shutdown is defensive: Windows `taskkill /F /T`, POSIX process-group kill.

`app.py` (was `mex_api.py`) is the **only** app entry point (no factory). Boot order inside
it: `freeze_support()` first line (PyInstaller fork-bomb guard) → the `--storage-maintenance`
and `--build-smoke-test` dispatches (both exit before Flask; the smoke routine is
`core/build_smoke.py`) → Flask + CORS
→ SocketIO(threading) stashed in `core.state` → optional SQLite vault migration
→ 38 `register_blueprint` calls → launch side-effects guarded by
`_IS_MP_SPAWN_CHILD` (vault autostart) → `socketio.run`.

---

## 3. Backend (`backend/`)

### 3.1 Layout

`app.py` is the bootstrap. Each product owns its `routes/` package and calls
the engines alongside it. Imports are rooted at `app/backend/`.

| Package | Ownership |
|---|---|
| `vault/` | Import and catalog mods. Shared catalog and menu engines also serve Projects. |
| `projects/` | Edit m-ex projects, install mods, export builds and run in-game tests. |
| `upload/` | Package and publish mods to the website. |
| `tracker/` | Index and analyze replays, watch, record, edit video and sync the cloud Vault. Combo Video's `video/combo_video/unlocked.py` records scheduled slow-motion footage in an owned child using an isolated profile. The historical `nucleome` identifiers still name the API, environment gate and SQLite DB. |
| `play/` | Unlocked library, verified client, launch and costume portraits. [Client feed](PLAY_CLIENT_FEED.md) |
| `randall/` | Assistant, coach and app MCP. [Workflow and module map](RANDALL.md) |
| `shared/` | Rendering, in-game automation, vanilla extraction, account, diagnostics and common routes. |
| `core/` | Configuration, state, jobs, gates, metadata and filesystem transactions. |
| `mexcli/` | Workspace access in `project.py` and one-shot commands in `commands.py`. |
| `nucleus_api/` | In-process scripting facade. [API](../../app/backend/nucleus_api/API.md) |
| `file_retry/` and `storage_*.py` | Standalone retry, storage maintenance and data-root lease. |
| `devtools/` and `scripts/build/` | CLI probes, generators and build hooks. [Harness](MCP_SERVER.md) |

One registry supplies stages (core/stages.py). Character extras use
`core/extra_types.py`. Regenerate the editor data after registry changes
with `python tools/build/generate_extra_types.py`. Replay stats
share their analyzer and pack aggregation with the offline builder.

### 3.2 Blueprints (HTTP surface)

`app.py` imports and registers each area's blueprints. Vault and Projects
attach to one blueprint object for custom fighters and stages, DAS, codes,
bundles, xdelta, menus and Extras. The Vault module defines it and imports the
Projects half at the bottom so both halves are ready before registration.
Shared work belongs in the engines, such as `vault/menus` and
`projects/install`. Tracker uses a similar pattern for the coach. Its route
module attaches to `nucleome_bp` before registration.

Flask checks the loopback Host before routing. API requests use the
per-launch backend token, with the narrow Tracker icon exceptions defined
in `shared/request_guard.py`. Ordinary image and audio elements can read
allowlisted public media paths. `shared/routes/assets.py` controls file
types and keeps protected storage out of those responses. Both startup log
handlers redact secret query values through `core/log_redaction.py`. The
request guard and log redaction each have backend tests.

For the current methods, URLs, blueprint counts and shared request contracts,
see [API Reference](API_REFERENCE.md).

### 3.3 The word "vault" means three things

| | Where | What |
|---|---|---|
| **Local vault (JSON)** | `storage/metadata.json` via `core/metadata.py` (`load_metadata` / `save_metadata` / `metadata_transaction`) | The mod library index. Dev default. |
| **Local vault (SQLite)** | `storage/vault.db` via `core/vault/`; `NUCLEUS_VAULT_DB=1` (packaged default), dual-writes JSON as rollback | Same data; `core/metadata.py` dispatches. [VAULT_SQLITE_MIGRATION.md](VAULT_SQLITE_MIGRATION.md) |
| **Cloud vault** | `tracker/cloud/vault_{client,sync,jobs,pair,assets}.py`, routes `tracker/routes/cloud.py` | Tracker feature: pair a phone by QR, push derived replay data to Supabase/R2. Unrelated to the two above. Gated by `NUCLEUS_VAULT`. |

`vault/routes/vault_backup.py` backs up the **local** vault. The top-level `vault/` package is the
Vault area's code (routes, importing, Ice Climbers, Echo); the local vault's storage layer stays in
`core/` (`core/metadata.py`, `core/vault/`).

Local catalog mutations use `metadata_transaction()` or the short-route
`metadata_write_transaction` adapter. JSON publication uses unique sibling files,
flush/fsync, and atomic replacement; existing unreadable JSON raises instead of
becoming an empty library. SQLite blob assembly starts one read snapshot.
`core/atomic_archive.py` separately serializes and validates ZIP rewrites before
replacement. These boundaries do not make asset bytes plus multiple catalogs one
transaction; expensive legacy writers still need coordination.

Vault restores own the staging tree and backup through the `vault_restore`
job. Recovery puts the moved-aside Vault back when publication was interrupted.
See [the restore endpoint](API_REFERENCE.md#post-apimexstoragerestore).

Replay sources come from `tracker/store/identity.py`. The scanner keys games
by path and prunes a listed folder after a complete scan finds replays there.
An absent or unexpectedly empty folder appears as Missing. Backups omit
machine-local paths and credentials.

Replay scan, combo pass, deep stats, cloud sync and cloud autorun use in-memory
jobs. The cloud chain waits for successful index and combo passes before
uploading and records wire-basis refresh only after a complete metadata pass.
It rejects stale credentials and clears account-derived checkpoints on token
change. See [the replay wire contract](raw-slp-vault.md) and
[Tracker endpoints](API_REFERENCE.md#tracker-blueprint-nucleome_bp).

`tracker/combos/highlight.py` is the one definition of a "best" combo: a
score from a stored combo row's own columns, used by the Combos tab's **Best**
sort, `tracker_combos` and the coach's `find_moments`. New rows are scored when
stored; the `combo_rank` job scores the rest when the tab opens, once per
`SCORE_VERSION`, without reading a replay.

### 3.4 External tools — how Flask reaches them

| Tool | Path constant (`core/config.py`) | Invocation style |
|---|---|---|
| MexCLI (C#) | `MEXCLI_PATH` | `mexcli/`: `mexcli.commands.run` / `run_json` for one-shot commands (the workspace-saving ones take the build lock), `mexcli.project.MexManager` for the open workspace and ISO export; a few modules still spawn it directly (`core/build_transaction.py`, `projects/install/texture_filename_table.py`, `projects/routes/codes.py`); every workspace-mutating call wrapped in `mexcli_lock` |
| HSDRawViewer (C#) | `HSDRAW_EXE` | One-shot `--csp`/`--model`/etc. calls in ~19 modules; structured clients only in `shared/rendering/session.py` (`--stream` WebSocket) and `shared/rendering/csp_pool.py` (`--csp-server` pool) |
| xdelta3 | `utility/xdelta*` | subprocess |
| Slippi Dolphin | user path from `slippi_bp` | `shared/ingame/boot.py` (isolated User dir); `dolphin_lock.py` enforces ONE Dolphin machine-wide |

`core/config.py` is the single source of every path and branches on
`sys.frozen` × platform. `core/state.py` holds module-level singletons
(`_mex_manager`, `_current_project_path`, `_socketio`).

The open project is checked before it is published: `/project/open` runs
recovery and has MexCLI read the project under `mexcli_lock`, then calls
`set_project_path(path, manager=...)`. A failed, quarantined or busy open leaves
the previous project open. Every open, close and delete bumps a generation.
Each request is pinned to the project that was open when it began
(`pin_request_project`), so `get_current_project_path()`, `get_mex_manager()`
and `get_project_files_dir()` answer the same project for its whole run. The
window sends the generation it is showing as `X-Nucleus-Project`
(`frontend/src/shared/transport/projectGeneration.js`); a request whose header
no longer matches answers 409 `project_changed` as soon as it touches the
project, whatever the route reports itself. Status, open, close, delete and list
are `@project_check_exempt`. A manager built for a project that was switched
away meanwhile is never cached. `mexcli.commands.run_json` locks the project its
command names, not the open one.

Costume reorder queues capture the workspace generation when their hook mounts
and send that generation explicitly with every batch. A delayed batch keeps its
original project even after the workspace unmounts during a switch; the backend
rejects it with `project_changed` instead of editing the newly open project.
Switch Project and Close Project wait for pending order saves to settle.

CSP pools reserve worker slots immediately and start a native process only when
its first job arrives. Ready workers render while other workers initialize;
an idle warm worker is reused before an unused slot. Native starts and one-shot
fallbacks share the launch stagger, while warm renders bypass it. ISO scans
default to at most four workers, bounded by logical CPU count and candidate
count; `MEX_CSP_PARALLELISM` overrides the CPU/default limit. Other CSP batches
retain the shared default limit of sixteen. Startup/job deadlines, blank-output
checks and one-shot fallback remain in place; Fox gun renders still use a fresh
process. Pools with no render jobs start no native processes.

### 3.5 Real-time

Flask-SocketIO uses threading mode and `manage_session=False`: Flask owns its
session, and socket authentication uses the backend token in one connect handler.
This avoids the managed-session copy assigning the pinned Flask version's
read-only request-context session property. Background jobs share one `job`
event (below); other events are ad hoc per feature: `test_progress|complete|error`
(interactive in-game sessions). The frontend holds ONE connection
(`shared/transport/socket.js`); consumers attach handlers through `channel()` /
`subscribe()`.

Background jobs go through `core/jobs.py` (`jobs.start(kind, fn, ...)`) as they
move off their own status dicts. A job has one status (`queued`, `running`,
then `done` | `failed` | `cancelled` | `interrupted`), and the `finally` always
writes a final one. Every change emits one `job` event with the whole record and
a `seq`. The record is also written to `output/jobs/<id>.json` on status changes
and on `job.own()` / `job.release()`. A kind registers `cleanup(name, value)`,
and a kind whose work blocks where it cannot check its stop (it waits on a
Dolphin) also registers `on_cancel(job)`: `cancel` calls it after setting the
stop, and it closes what the work waits on (`replay_watch` its playback Dolphin,
`ingame` an automated test's Dolphin or an interactive session's stop event).
Because the hook breaks the work on purpose, a job of such a kind that fails
after its Cancel ends `cancelled`. Project and Vault skin exports call
`job.begin_completion()` once their result is staged and ready for the atomic
replace. It honors a pending stop and declines later requests to cancel.
In-game jobs hand `job.stop_event` to the Dolphin boot (`shared/ingame`), so a
test queued behind the Dolphin lock or still booting stops without waiting out
a timeout.
Whatever a job still owns when it ends is cleaned up then, before its final
status goes out, so a `single` kind stays busy until that is done. Whatever it owned
when the process died is cleaned up at the next start by
`recover_interrupted()` (in `app.py __main__`, not in worker children), which
marks the job `interrupted`. Owned items are undone newest first (owning a
name again makes it the newest), so a render's Dolphin is closed before the
throwaway ISO it holds open is deleted. Records name their owner (pid + start
time), so a second live backend's jobs are left alone. `critical=True` holds shutdown
through `critical_ops`; `single=True` refuses a second job of the kind
(`JobBusy`). A thread that cannot start fails its job at once, so a `single`
kind never stays busy behind it. A kind registered with `keep=N` (one that runs
often and owns nothing, like the scans the cloud loop starts every ten minutes)
never touches disk and remembers only its newest N ended jobs, so a death leaves
nothing to recover. The window keeps one store (`frontend/src/shared/jobs/`): it upserts
`job` events by `seq`, resyncs from `GET /api/jobs` on every (re)connect (a
running job of a dead backend process that the new list leaves out ends there as
`interrupted`, quietly), keeps
the newest 20 ended records per kind, and screens read it through `useJob(id)` /
`useActiveJob(kind)` / `useLatestJob(kind)`;
`jobOutcome(job)` turns an ended record into `{ ok, result | error }`.
The project export panel submits `POST /api/play/shelf/add` through `shelfAdd.js`, with a chosen
cover sent as multipart. Re-exporting the same project updates its card. The card keeps the project's location
(`projectPath`), which is private: `shelf.public` leaves it out and `core/log_redaction.py` masks it in reports.
`POST /api/play/shelf/<id>/project` finds the project by the card id in its folder, among the files the project
picker lists. The shelf lists exported
projects and the two built-ins. Older entries that play a modded disc stay in the stored shelf
but are skipped when reading it. Vault patch and bundle playback uses its separate Dolphin routes.

The Vault's character sounds blueprint handles
`GET/POST/DELETE /api/mex/storage/costumes/sound-pack` by character and skinId.
The costume ZIP holds `voice.ssm`. Project installs snapshot it in `nucleus_skin_sounds/`
outside the disc tree, keyed by filename, replacement slot, visibility and model digest.
The comparison joins vanilla fighter subaction calls through the language's SEM scripts
to absolute SSM samples, using the existing m-ex names captured by first-run setup. Unlocked export uses
the existing per-costume voice import. Whole-fighter sound installation is independent.

`InterruptedJobsNotice` (App.jsx) tells the user once about an interrupted job
and its cleanup notes, then posts `/seen`.

`api/jobs` exposes job records to the frontend. Look for
`jobs.register_kind` calls to find the owners and cleanup functions. The
backend's native helpers are tied to its lifetime by `core/child_procs.py`.
`core/child_env.py` scrubs secrets before a subprocess reads user files.
Rigswap receives its provider key and the build worker receives settings and a
private backend token. `tests/backend/test_helper_environment.py` checks the
subprocess entry points. For Unlocked game observation see `play/launch.py`
and `shared/play_watch.py`.

### 3.6 Layering rules

Enforced by convention and review (the one test-checked rule is marked). New code follows them; the
exceptions are listed so nobody copies them.

1. **Route modules import engines, never other route modules.** A route module is anything under a
   `routes/` package. Shared logic lives in an engine package (`vault/catalog/`, `vault/importing/`,
   `vault/menus/`, `projects/install/`, `shared/...`) that both route modules import. Deliberate
   exceptions: (a) blueprint-sharing halves: `projects/routes/*` import the Vault's blueprint object
   from `vault/routes/*` and add their routes to it, the Vault module imports its install half at its
   bottom; `randall/routes/coach.py` and the feature modules of `tracker/routes/` import
   `nucleome_bp` (and the helpers defined beside it) from `tracker/routes/nucleome.py`; (b) the
   assistant's in-process handler calls in `randall/delivery/game_tests.py`, which run the Test in
   Game handlers of `projects/routes/test_in_game.py` directly. There are no other route-to-route
   imports (the last ones moved out 2026-10-03: the cloud-token helpers into `tracker/routes/nucleome.py`,
   the report transport into `shared/diagnostics/bug_report.py` and `randall/reports/report_transport.py`,
   the export job into `projects/install/export_job.py`). Check with
   `git grep -n -E "(from|import) (vault|projects|upload|shared|tracker|randall)\.routes" -- app/backend`:
   only `app.py`'s blueprint registry and the two exceptions above should match.
2. **`mexcli/project.py` and `file_retry/` never import `core`** (`mexcli/project.py`: checked by
   `tests/backend/test_backend_layout.py`, because `core.state` imports it while `core` is still
   initialising). `mexcli/commands.py` may import `core`. The two `storage_*.py` bootstrap files
   import neither `core` nor the app.
3. **`app.py` registers blueprints and nothing else**; it never imports `nucleus_api/`, and no
   package imports `app`. `devtools/` is not part of the app: its only imports are lazy imports of
   `devtools.frameshot` (`nucleus_api/game.py`, `shared/ingame/verify_costume.py`).
4. **`__init__.py` files hold no logic** except where a package re-exports the names of the module it
   replaced, a route
   package assembles its blueprint (`vault/routes/custom_characters/` also holds routes), or the
   package is a single store (`core/vault/`, `file_retry/`).
5. **If it is not in the installer it is not in `app/`.** Dev-only tools, tests, benchmarks and
   experiments live in the repo-root `tools/`, `tests/`, `eval/` and the private side repos; `app/`
   holds only what the installer ships (plus `app/scratch/`, which is gitignored, and the developer READMEs
   beside the code, which the spec keeps out of the bundle). Vendored
   dependencies (the MexManager fork, HSDLib, the AI runtime) live in `app/utility/`.
6. **Randall's pipeline packages never import the turn loop.** `randall/assistant/` registers the tools of
   `recolor/`, `model_import/chat/`, `website/` and `delivery/` and reads `reports/`; those packages import the
   helpers in `assistant/` (`mod_files`, `vault_items`, `approvals`, `tasks/`, ...) but never `engine.py`.
   Check with `git grep -n -E "from randall\.assistant import .*engine|randall\.assistant\.engine" -- app/backend/randall`:
   only `randall/routes/assistant_bp.py` should match.

---

## 4. Frontend (`frontend/`)

Vite 7 + React 19, plain JS (no TypeScript). **No router, no state library,
no HTTP client library.** `vite.config.js` proxies `/api`, `/storage`,
`/vanilla` to Flask in dev and writes `.vite-port` for Electron.

### 4.1 Shell and navigation

`frontend/src/App.jsx` owns: app mode (`nucleus` | `nucleome` | `play`, the last
only where Play is built in; persisted in `localStorage`, themed via `<html data-mode>`:
`index.css` re-points the colour tokens per mode, Tracker to green and Play to the
`--color-play*` purple tokens), active tab (plain state, all
panels stay mounted and are hidden with `.app-panel--hidden`), vault
`metadata` + `onRefresh`, setup gate, download queue.

Paths below are relative to `frontend/src/`. Every tab is its own lazy chunk
(`React.lazy` in `App.jsx`; the Tracker pages are lazy inside `NucleomeApp.jsx`).
Tab ids stay `upload` / `storage` / `mex` / `settings` and mode ids `nucleus` /
`nucleome`: they are sent to Randall as page context and persisted, so the folder
names (`vault/`, `projects/`, `tracker/`) are not ids.

| Mode | Tab | Component |
|---|---|---|
| nucleus | Upload (account-locked) | `upload/UploadPage.jsx` |
| nucleus | **Vault** | `vault/StorageViewer.jsx` → `vault/ModeToolbar` → Characters / Stages / Menus / Patches grids + detail views + ~35 editor modals |
| nucleus | Vault ISO import | `vault/import/VaultImportSurface` → `IsoScanModal`; `IsoScanProgress` / `isoScanProgressModel` for the square shine loader, `isoScanMonitor` for socket/poll recovery, `IsoScanResults` for candidates and saved vault previews |
| nucleus | **Install** (Projects) | `projects/MexPanel.jsx` → `projects/ProjectSelector`, `projects/CharacterMode` + `projects/characters/*`, `projects/StageMode` + `projects/stages/*`, `projects/MenuMode` + `projects/menus/*` |
| all available modes | **Settings** | One header entry and one `settings/Settings.jsx` instance. Shared sections and Nucleus, Tracker and Unlocked tabs use `settings/settingsNavigation.js`. |
| nucleome | AI | `randall/coach/CoachPage.jsx` |
| nucleome | Lucky Stats / Stats / Replays / Combos | `tracker/{luckystats,stats,replays,combos}/*Page.jsx` |
| nucleome | Latest-request cancellation; first-page data before secondary metadata; deferred playback dialogs | `tracker/lib/latestRequest.js`, `tracker/combos/comboPageRequest.js`, `tracker/combos/CombosPage.jsx` |
| nucleome | Combo row move chips: a chain too long for the row scrolls sideways (wheel gesture that starts on it, mouse drag, trackpad) with edge fades | `tracker/combos/ComboMoves.jsx`, `tracker/combos/comboMovesScroll.js` |
| nucleome | Combo Video | `tracker/video/*` |

The shell opens Settings on the current mode's tab. The `nucleus:open-settings`
event can pass a `detail.section` to open a specific section without changing the
app mode. The Tracker tab owns replay folders, start.gg and Cloud. Unlocked shares
the launcher, shelf and client job state with Games through the gated Play chunk.
`play/PlaySettings.jsx` shows the selected version and launches the same native settings window as
the Games shortcut through `POST /api/play/settings-window`. The Nucleus Unlocked card handles
client installs and updates, including progress, cancellation and staged updates.
Unlocked's `play/PlayHeaderAudio.jsx` uses `usePlayHeaderAudio` to read Volume and Music on entry and
window focus. Focus refresh waits for a slider drag and pending writes to finish. The
`/api/play/audio` route saves to the project copy during launch, play and exit, then to the shared
game settings. Each attempt takes the game's lock on the resolved file. The shelf lock serializes
both saves and the audio baseline update with project exit writeback. Exit can recover a partial
bar save or carry forward a later game save when the shared value still matches the baseline.
Settings, Unlocked, project creation and first-run setup use `shared/config/gamePaths.js`.
The window-only settings endpoints reconcile older browser values through
`shared/game_path_record.py`. When the current location is missing, an existing
legacy location takes precedence. An alternate path stays in the same machine-local
record for Find. The renderer publishes accepted writes and refreshes both records
on window focus. The launcher and vanilla reference extraction read the shared ISO
record. MCP uses the Slippi Dolphin record in `shared/ingame/slippi_settings.py`.

`src/` holds the shell (`App.jsx`, `App.css`, `main.jsx`, `index.css`) and one folder per
product area; there are no `components/`, `hooks/`, `services/`, `utils/` or `config/` folders
(dissolved 2026-10-03 into their owners). First-run setup is `setup/FirstRunSetup.jsx`; the
export flow is `projects/export/IsoBuilder.jsx`; the skin and stage editor is
`vault/editors/SkinCreator.jsx` beside its hooks (it composes `useViewerPose`, the
viewer-protocol handler `skinCreatorViewerMessages.js`, `skinCreatorLaunch.js`,
`skinCreatorSave.js`, `textureFileActions.js`, `useTextureCanvasLoad` and the
`PreviewPanel` / `TextureViewBar` / `ColorToolsPanel` panels); the 3D viewer host is
`shared/viewer/EmbeddedModelViewer.jsx` (`shared/viewer/viewerPair.js` resolves paired-preview
startup and acknowledgements); the dev premium override is `settings/DebugTierToggle.jsx`.

### 4.2 Directory map

Product code lives under `vault/`, `projects/`, `upload/`, `tracker/`,
`randall/` and `play/` in `frontend/src/`. The shared transport, job store,
viewer sessions, settings paths and UI primitives live in `shared/`. Settings
and first-run setup each have their own folder. Keep mode and tab IDs stable
because they are persisted and sent as assistant context.

### 4.3 Data flow conventions

- **Backend calls:** `shared/transport/api.js` is the one HTTP client —
  `api.get/post/put/delete/blob(path)`. Short paths resolve to `API_URL`
  (`/api/mex`), absolute `/api/...` paths to `BACKEND_URL`. A resolved promise
  means the call worked; network failures, non-2xx and the backend's
  `{success:false}` envelope all throw `ApiError` (`.status`, `.data`). Raw
  `fetch` survives only for streaming (coach SSE), blobs with
  `Content-Disposition`, data-URIs and external downloads.
- **Socket.IO:** `shared/transport/socket.js` owns the single connection;
  consumers use `channel()` (scoped `on/emit/disconnect`) or `subscribe({...})`.
- **State:** `useState` + prop drilling from `App.jsx`; shared hooks; 
  `localStorage` for cross-session flags; one React context (`TipCtx` in
  `tracker/stats/StatsTooltip.jsx`). Window events `nucleus:open-settings`,
  `nucleus:open-play` (Export to Unlocked Games), `nucleus:open-install` (Games to Install: a project to
  open, or the picker), `nucleus:entitlement-changed` as a tiny bus.
- **Electron IPC:** `window.electron.*` (~45 call sites) for dialogs, updater,
  `openExternal`, and the `viewer*` family driving HSDRawViewer.
- **Styling:** global CSS, BEM-ish names, `var(--color-*)` everywhere. Two
  shapes: a component imports its own stylesheet, or — for the Vault and
  Install tabs — the host (`StorageViewer.jsx`, `MexPanel.jsx`; likewise `SkinCreator.jsx`
  for its split sheets) imports a
  shell stylesheet followed by the feature stylesheets **in a fixed order**;
  that order is what keeps the cascade identical to the old monoliths, so
  don't move those imports without re-running the split proof. The same holds
  for `App.jsx` (`App.css`, then `shared/ui/buttons.css` and `shared/ui/modals.css`). The
  2026-10-03 split of `FriendsPage.css` (removed with Friends in 0.8.16), `App.css`, `IsoBuilder.css` and `ChatUI.css` into
  per-component sheets was checked pair by pair on the built CSS, lazy chunk load order
  included; two rules stay beside the rule they must keep their order with (`.brand-toggle h1`
  after `.app-header h1` in `App.css`, `.coach-split-col .coach-turn` before `.shared-chat .coach-turn` in `ChatUI.css`).
  Everything is
  global: the same class in two files shadows by load order (`.shared-note`
  is defined in `vault/extras/ExtraEditorModal.css` and `projects/MexPanel.css`; the latter
  loads last and wins). 8 Vault modals inject `<style>` strings instead
  (largest: `vault/characters/poses/poseManagerStyles.js`).

---

## 5. Electron (`electron/`)

| Package | Ownership |
|---|---|
| `main.js` and `preload.js` | Lifecycle, shared context, packaged gates and the sandboxed `window.electron` bridge. The preload stays self-contained at its current path. |
| `runtime/` | Backend child, port handshake, scrubbed diagnostics and owned-process shutdown. |
| `storage/` | Root selection, offline move and recovery before the backend starts. [Storage location](STORAGE_LOCATION.md) |
| `viewers/` | Native renderer lifecycle, frame acknowledgement and Windows Dolphin capture. [Streaming](VIEWER_STREAMING.md), [Climber pairing](ICE_CLIMBERS_PAINT_PROTOCOL.md) |
| `protocol/` | Allowlisted `nucleus://` entry points and acknowledged renderer handoff. |
| `updates/` | Signed manifests and downloads, polling and version precedence. [Preview channels](PREVIEW-0.9.0.md) |
| `shell/` and `ipc/` | Window, external links, the old login-item migration and trusted IPC handlers. |

`main.js` passes one `ctx` to these modules. IPC handlers use
`ipc/trust.js` to check the app's renderer origin or packaged `index.html`.
`frontend/rendererCsp.js` inserts the packaged renderer's CSP and
`frontend/src/shared/rendererCsp.test.js` tests its directives. Viewer
requests and frame events use separate correlation IDs. The Windows
`NUCLEUS_VIEWER_TRANSPORT=embedded` switch selects the diagnostic fallback.

## 6. Data on disk (all gitignored)

Installed builds can schedule a data-folder move in Settings. On the next full
launch, `storage-host` prepares storage before starting the backend or delivering
imports. `backend/storage_relocation.py` runs through the backend's early
`--storage-maintenance` entry point without Flask/core initialization. It holds
an exclusive root lease and SQLite write locks through verified publication and
the activation acknowledgement. Normal managed backends hold shared lifetime
leases (`storage_data_lock.py`). The original folder is retained.

`NUCLEUS_DATA_ROOT` selects the full writable root below; `scratch/` and child
process temporary files follow it. Electron's profile/browser storage stays in
its original location, including the atomic `storage-location.json` pointer.
Missing selected drives fail with explicit recovery instead of creating another
library. Developer and legacy root overrides disable the Settings move workflow.
See [STORAGE_LOCATION.md](STORAGE_LOCATION.md) for boundaries and recovery.

| Path | Owner | Contents |
|---|---|---|
| `storage/` | **the vault** (`NUCLEUS_STORAGE_DIR` override) | Per-character costume dirs, `custom_characters/`, `custom_stages/`, `das/`, `menus/`, `bundles/`, `codes/`, `xdelta/` (base patches incl. the Ace build), `skinlab_materials/`, `_csp_hd_cache/`, `metadata.json` + `vault.db`, `nucleome.db` (replay index), `nucleome/`, `combo_video/`, `ai_studio.json`, `openrouter.key` (encrypted), `vanilla_iso.json`. **`test-base/` is NOT test scratch** — despite the name it holds (a) the vanilla CSP reference bank the app derives at first-run setup (152 DATs + `csp-references.json` + `bone-refs/`; `first_run_setup.py:183`) and (b) in a dev checkout, the FULL vanilla ISO `files/` extraction (~1,000 files) that the extras tooling (`extras_audit.py`, `effect_probe.py`), `test_build.py` and ~40 backend tests read. Regenerate (b) with `shared.vanilla_extract.vanilla_refs.extract_iso_files(<vanilla.iso>, <tmp>)` → copy `<tmp>/files/*` in, then re-derive menu refs (`menu_refs._derive_hud(files_dir, menu_refs.MENU_REF_DIR / 'hud_vanilla')`) — setup derives the HUD manifests from whatever is present, so a partial `test-base` yields wrong `manifest_usd.json`. `test-builds/` and `test-runs/` are genuinely regenerable (test-ISO output; `test-builds/pristine-base/` is the ~1.4 GB m-ex project of the vanilla ISO that every test build copies, rebuilt on demand by `projects/install/pristine_base.py`) |
| `projects/` | m-ex projects | One dir per project (~1.4 GB each: a full ISO layout). Test builds pile up here |
| `output/` | runtime scratch | ISO scans, exports |
| `logs/` | runtime | Rotated backend logs, embedded-viewer logs |
| `user_settings.json` | legacy | Old storage-path pointer |
| `dist-backend/`, `build/`, `dist-electron/`, `releases/` | build outputs | PyInstaller + C# payload, installers |

---

## 7. Feature gating (one table)

| Feature | Packaged backend env (`electron/main.js`) | Viewer flag (`shared/config/features.js`) | How the UI hides it |
|---|---|---|---|
| Combo Video | Default on in every package. `NUCLEUS_COMBO_VIDEO=0` disables its backend | `COMBO_VIDEO_ENABLED` | The tab requires the editor page in the checkout |
| Randall / Tracker AI | Default on with the assistant runtime and coach package. `NUCLEUS_RANDALL=0` disables its backend | `RANDALL_ENABLED` (dev or `VITE_ASSISTANT_PREVIEW=1`, with coach source present) | The tab and chunk follow the AI build flag and coach source |
| Unlocked (gate `play`) | `NUCLEUS_PLAY=1` in stable packages for Windows, Linux, and native Apple silicon on macOS 15 or later (`releaseFeatures=play`), and in Play test packages (`previewFeatures=play`). The backend checks Mac compatibility again before registering routes | `PLAY_ENABLED` requires dev or `VITE_PLAY_PREVIEW=1` and follows Electron's runtime gate. Build scripts include Play when `ship_guard.py gate play` passes | When closed, the mode switch and Settings omit Unlocked, exports omit the Unlocked shelf action, and `/api/play/*` returns 404 |
| Unlocked custom fighters | Off unless the backend starts with `NUCLEUS_UNLOCKED_FIGHTERS=1` | `unlockedFighters` from `/api/mex/setup/status` | Hides plugin export and its settings, omits `/api/mex/melee-unlocked/*`, skips project fighters with one count and launches with `--fighters-dir none`. Character Creator, ZIP sharing, project editing and ISO builds stay available. |
| Nucleus assistant (Randall's chat + the app MCP) | `NUCLEUS_ASSISTANT` (shipped 0.9.0 — no longer forced off; the variable stays as the kill switch) | `ASSISTANT_ENABLED` (DEV, or `VITE_ASSISTANT_PREVIEW=1`, which every build script sets when `ship_guard.py gate assistant` passes) | On in every package. To hold it back for a build, set `packaged_off=True` in `core/gates.py` and put it back in `main.js`'s list: the spec, the stage (Blender, rigswap), the frontend flag and the frozen smoke all follow, and a `previewFeatures: ["assistant"]` package opens it again |
| Build commit (assistant) | `NUCLEUS_BUILD_COMMIT=0` | — | A prepared menu + code change can still be inspected and authorized; `nucleus_api.builds.commit_change` and `/api/mex/builds/changes/<id>/approve` refuse outright (`outcome=build_commit_disabled`) rather than half-applying. **Stays off in a preview package too** |
| Delivery to the game (assistant) | `NUCLEUS_DELIVERY=0` | — | `randall/delivery/deliver.py` refuses with a sentence; delivery rebuilds and overwrites the file someone boots, so it is closed until the path is exercised on real builds. **Stays off in a preview package too** |
| Any-mod download (assistant) | `NUCLEUS_ANY_MOD_DOWNLOAD=0` | — | Randall still searches, inspects and previews every public post, and still downloads the three published export types (`character_dat`, `stage_dat`, `effects_dat`). A post whose only file is `other` — a menu DAT, a whole-mod archive — reports `can_download=false` and the refusal names the website's own download button. **Stays off in a preview package too**, until the archive containment, nested-budget and destination-binding work from the 2026-09-22 security review is signed off |
| Wish submission | `NUCLEUS_WISH_SUBMIT=0` | — | Wishes are still classified, recorded and counted locally; `POST /api/mex/wishes/<key>/submit` returns `submission_disabled`, the footer offers no "Review and send", and nothing may claim a report was sent. **Stays off in a preview package too** |
| Cloud Vault | `NUCLEUS_VAULT` (shipped 0.7.2 — no longer forced off) | — | `VaultSection` hides on HTTP 404 from `/api/nucleome/vault/status` |
| Tracker mode itself | `NUCLEUS_NUCLEOME` (shipped 0.7.0 — no longer forced off) | `NUCLEOME_ENABLED = true` | wordmark toggle |
| Tracker AI access | — | Patreon entitlement in `CoachPage` | The AI tab explains access and keeps the composer closed without entitlement |
| Trailer capture | — | `VITE_SHIP_GATES=1`, `VITE_RECORD_MODE=1` | strips dev chrome, hides studios |

The backend half of every row above is declared once in `backend/core/gates.py`;
`electron/main.js` carries the packaged-build list and `tests/backend/test_gates.py`
fails if the two drift.

**Since 0.8.16 a closed gate's code is not in the installer at all**, not just
switched off (owner, 2026-11-04). The backend packages each gate owns are named
once, in `backend/core/build_smoke.py` `_GATED_PACKAGES`: the assistant is
`randall`, `nucleus_api`, `shared.aiengine`, `shared.modellab` and
the build-change approval route (`projects/routes/menus/build_changes.py`);
the Tracker coach (gate `randall`) is `randall.coach` and `randall.routes.coach`,
inside the assistant's package; Combo Video is `tracker.video.combo_video` and
`tracker.routes.combo_video`; Unlocked is `play`. Stable builds carry the assistant and Combo Video.
Private stable builds also carry the Tracker coach. Unlocked ships on Windows since 0.10.0,
on Linux since 0.10.1, and on Apple silicon Macs running macOS 15 or later.
`PLAY_IN_STABLE` enables this through `releaseFeatures=play` in the packaged manifest.
[PLAY_CLIENT_FEED.md](PLAY_CLIENT_FEED.md#play-in-stable-builds) describes the wiring.
`tools/build/mex_backend.spec` includes gated packages when `ship_guard.gate_ships` says
they ship and fails if any excluded packages
reach the bundle; the frozen `--build-smoke-test` re-checks from inside
the exe; `ship_guard` refuses a stage whose `frontend/dist` still has a closed
gate's chunk, or lacks a shipping gate's chunk (`GATED_FRONTEND_CHUNKS`). `app.py` imports and registers a gated
blueprint only while its gate is open, so a closed gate's routes 404 by not
existing. Shipped code that needs something from a gated package gets it moved
into shipped code instead (`shared/mod_files.py`, `core/gecko_codes.py`,
`watch_mods.COMBO_RENDER_KIND`); `tests/backend/test_stable_build_boots.py`
boots the app with the packages unimportable (stable, preview, and the assistant held back) and
`tests/backend/test_stable_build_imports.py` refuses an ungated import of one from outside its gate
(the assistant's own code included, for the coach) and pins what a stable build carries. Storage backend switches `NUCLEUS_VAULT_DB` and
`NUCLEUS_VAULT_DUAL_WRITE` are unrelated to the cloud vault and are not gates.

**A gate is also closed when its code is not in the checkout.** The public source
drop (`tools/public_drop.py`) leaves out the coach's packages and
frontend folder, and a clone of it runs as a dev checkout, where every gate
defaults open. `gates.present(name)` is False when one of the gate's
`_GATED_PACKAGES` has no source on disk (frozen builds check for the coach package in the archive), and
`gates.enabled` then reads closed, so `app.py` and every gated call site skip it as
in a stable build; an ImportError inside a package that is there still surfaces.
The viewer loads both pages through `import.meta.glob`, which matches nothing
without the page's file. The coach also requires dev mode or
`VITE_ASSISTANT_PREVIEW=1`. Tests of shipped code that touch the
left-out code skip that part there (`tests/gated.py` `needs()`).

**Three `NUCLEUS_*` variables Electron sets are infrastructure, not gates**, and
`test_gates.py::test_electron_sets_no_other_nucleus_gate` lists them so a real
gate cannot be smuggled in beside them:

| variable | what it is |
| --- | --- |
| `NUCLEUS_APP_VERSION` | the spawning app's version, for diagnostics and bug reports |
| `NUCLEUS_BACKEND_TOKEN` | authenticates the app's private backend process. **Printed to the backend's stdout at startup**, which is how the test harness picks it up — so holding it does not mean being the app's window |
| `NUCLEUS_UI_APPROVAL_KEY` | a second, per-run secret that does. Never printed and never served: Electron hands it, with the backend token, to the app's own page over IPC (`renderer:secrets`, a synchronous call from `preload.js` → `window.electron.uiApprovalKey`; never the renderer's command line, which other local users can read on Linux) and to the backend's environment. `core/ui_channel.window_refusal` checks it on: `POST /api/mex/builds/changes/<id>/approve`; the MCP's window questions (`/api/mcp/window/confirmations`); `POST /api/mcp/window` and `POST /api/mcp/account` (what MCP calls run and whose usage they spend); `POST /api/assistant/chats/<id>/approvals/<approval_id>`; `POST /api/mex/chat-reports/submit`; the MCP problem reports waiting for the person (`/api/mcp/window/problem-reports`); Play's writes (`/api/play/*`); and the Melee Unlocked export. Those are decisions a person makes in the window, not anything that can reach the port (the user's own AI over MCP holds the backend token too). The frontend attaches it in `shared/transport/api.js` (`WINDOW_ONLY`). With it unconfigured those endpoints refuse outright (503) |

**Patreon is not a release gate, and it no longer gates much.**
Everything shipped on the desktop is free — Replays, Combos, Stats, Watch Lite,
Watch with mods and share links — except whole-library sync, which feeds the
phone and is priced with it. Signing in with Patreon is still required for the
features that touch our servers, but a free $0 account is enough to share: the
link exists so users are countable and bannable. The paid things are enforced
**server-side** (or by the backend, for sync), not by `usePremium`:

| Paid thing | Where it is enforced |
|---|---|
| The phone (the $5 tier) | `resolveOwner`'s device-token branch requires `patreon_links.is_active`; `vault-sync` `pair` returns `pledge_required` to a free desktop |
| Whole-library sync | `POST /vault/sync` → 402 `pledge_required`, and `vault_jobs._read_settings` forces `auto_sync` off, both keyed on the `vault_pledge_active` kv value. It exists to feed the phone, so it is priced with the phone |
| Randall | The entitlement service provisions a per-member key with free refill or monthly usage. `CoachPage` checks access before enabling chat. |

"Paid" for the cloud is `shared/account/cloudPlan.js` `isCloudPaid`: any paid
tier, i.e. ai-entitlement `source: 'patreon'` (a live pledge or the rest of a
paid month). It is NOT ai-entitlement's `active`, which also covers AI-only
access (grants, the free pot in AI free mode) and drops to false for payers
while AI is paused. `usePremium`, the launch mirror and the Cloud hero all use
it. The Cloud hero (`tracker/cloud/CloudHero.jsx`) is the one place that sells
and explains each level; a pledge turning paid for the first time on an
install turns `auto_scan`/`auto_sync` on where the user never set them and
starts the chain. The pledge is only mirrored when the answer says something
about it (`cloudPledgeKnown`: not on a failed check, not while AI is paused
unless the membership is 'paid'), a new token is unpaid until told, and only
one autorun chain runs at a time (it is one `cloud_autorun` job). Token changes
are handled one at a time (`_token_lock` in `tracker/routes/cloud.py`), so a
token still being checked with the vault cannot land after a later sign-out.
A sign-out whose clear never reached the backend is remembered in
localStorage (`shared/account/signOutPending.js`) and sent again by the launch
mirror. The Cloud card's phones and pairing code belong to the account the
token was sent for (`tracker/cloud/cloudAccount.js`): linking another Patreon
drops them, and revoking the phone a code just paired takes the code down.

Sharing one replay is **not** paid, and `POST /share` uploads the game if it
isn't in the vault yet — on the free tier that is the only thing that ever
puts a replay in R2. `vault_pledge_active` is mirrored from the viewer by
`POST /vault/token` (the backend cannot run the Patreon entitlement check
itself); absent means "never told" and keeps working, only an explicit `false`
disables. That mirror is a viewer-side gate with a server-side backstop, not a
security boundary — it doesn't need to be one, because pairing a phone is
refused independently, so a free account that forced an upload would still
have nothing to read it on.

The ban lever is `patreon_links.banned_at`, checked in `resolveOwner`'s
app-token branch. It exists because ungating desktop means `is_active = false`
no longer stops anyone there.

---

## 8. Everything else in `app/`

The toolchain manifests in `app/utility/` pin MexCLI, HSDRawViewer and other
dependencies. Fork changes land as new releases and manifest pins.
[Development setup](DEVELOPMENT.md), [model import tools](MODEL_IMPORT_TOOLS.md)

## 9. Compatibility

Current fighter-port tools live in `tools/fighterport/`. Historical side
projects that depend on the v4 importer can point `NUCLEUS_REPO` at a
checkout of `archive/v4-importer`.

## 10. Dev workflow

```bash
tools\dev\run.bat --check       # Windows dependency-only preflight, no app launch/build
tools\dev\run.bat               # Pinned native tools check/fetch, then owned Vite + Electron/Flask
tools\dev\run.bat --rebuild     # Force a re-fetch of MexCLI/HSDRawViewer
npm run dev            # Flask + Vite in a browser
npm run wiki           # (from app/) user docs at 127.0.0.1:4173/wiki/
app/venv/Scripts/python -m pytest tests/backend -q     # from the repo root; fast set only (about 4.5 min); -m slow runs separately
cd frontend && npm run build && npm test                 # bundle + utils tests
tools\build\build_logged.bat                         # full Windows installer
```

Prefer the `melee-harness` MCP (`tools/harness/harness_mcp.py`) for anything
in-game, CSP, DAT, MexCLI or HSDRaw related — [MCP_SERVER.md](MCP_SERVER.md),
[INGAME_TESTING.md](INGAME_TESTING.md). Release recipe:
[RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md), [RELEASE_PIPELINE.md](RELEASE_PIPELINE.md).

### Shared Randall presentation and approvals

| Module | Responsibility |
|---|---|
| `backend/randall/assistant/engine.py` / `live_runs.py` | Independent provider-reply and direct-download runs (`engine.start`), per-run messages/approvals and serialized shared transcript saves (`live_runs`); records each turn's `routing` (router answers, workflow lane, models) on the answer |
| `backend/randall/reports/chat_report.py` / `frontend/src/randall/chat/ChatReportModal.jsx` + `chatReport.js` | "Report this chat": transcript, tools, routing, model requests, cost and errors for one conversation; scrubbed, size-capped, frozen before consent, idempotent two-stage send (mobile twin: `services/mobile/src/chat-report.js`) |
| `backend/randall/delivery/game_tests.py` | Validated chat targets and request-owned app settings over existing single-mod test handlers; durable session ownership, status and Stop; exact exported costume tests without vault imports |
| `backend/randall/assistant/clone_character.py` / `backend/vault/echo/clone.py` | Immutable costume handles to complete five-costume Echo packages; native texture recolors and portrait rendering, staged vault publication, retry deduplication and retained donor data |
| `frontend/src/randall/assistant/GameTestCard.jsx` / `gameTestSession.js` | Inline manual-play card, scoped status recovery/Stop, existing Dolphin video renderer; history never launches a process |
| `frontend/src/randall/assistant/StudioCards.jsx` / `studio.js` | model import cards routed by the `studio_import` reply tag: the `import_model` job card (the fighter, its time on the status bar's clock, the running lines, where it stopped, the costume file's portrait, the vault save); an older chat's v4 import reply draws plainly from the same fields; for chats from before it, the studio's stage cards with pictures and full-size view, the stage-10 in-game triptych, `fresh_eyes`, `look`, `decide`, `import_status` |
| `backend/shared/mod_files.py` | Immutable file handles and bounded upload/archive/DAT inspection (in `shared/` since 0.8.16: the stage editor, viewer and Echo cloning use it in stable builds); opening a vault costume as a working copy is `randall/assistant/vault_items.py` `open_vault_file` |
| `backend/randall/assistant/hsdraw.py` | Fixed headless HSDRaw operations over file IDs, copy-only edits and new-costume vault saves |
| `backend/randall/model_import/chat/studio_import.py` | The model import in chat, routed per turn (`turn_mode`): an import turn is offered `import_model` with `search_docs` and `test_in_game` and its recipe card; after a finished import, normal turns are also offered `import_model` so the same model can go on another fighter; every other turn is a normal Randall turn; tags every reply `studio_import: {tool, id}` and registers its pictures as chat files |
| `backend/randall/model_import/chat/import_job.py` | `import_model`: rigswap as a subprocess (the installer's own, or the developer's), the fighter it goes on or picks, progress to the running card, Stop by its PID tree, the vault save naming the project (`studio/finish.py`), the reply (`done`, `failed` with where and why, `cancelled`) |
| `backend/randall/assistant/stage_scene.py` | Stage object inspection/preview and scenery transfer over immutable file IDs; validates selection, transforms and copied-instance lineage |
| `backend/randall/recolor/skin_lab.py` | Private copy-only costume viewer sessions; full-resolution palette groups, hue/saturation recolors and reset, camera previews, immutable exports; two-session cap and 15-minute idle cleanup |
| `backend/randall/assistant/vision.py` | Server-resolved lab PNGs converted to bounded images for model context after tool replies; image bytes stay out of stored chats |
| `backend/randall/recolor/materials.py` | Shared skin/stage material actions; validates live-discovered IDs, RGBA and finite bounded numeric values before native commands |
| `backend/randall/recolor/texture_material.py` | Fresh material swatches, mask/candidate previews, geometry projection or pixel tiling, absolute refinements and reset in private costume sessions |
| `backend/randall/recolor/texture_inspection.py` | Live texture geometry summaries, paged contact sheets and temporary on-model highlights using renderer indices |
| `backend/randall/assistant/continuity.py` | Immutable edit checkpoints and bounded source/swatch/session/preview state reconstructed from server-owned receipts |
| `backend/shared/aiengine/image_api.py` | OpenRouter Image API adapter for swatches; request-scoped or stored credentials, bounded PNG decoding, reported cost, no automatic retries/cache |
| `backend/shared/aiengine/fast_lane.py` | Shared per-turn Gemini retrieval path for assistant and coach; scoped tools, whole-batch validation, private handoff with original history, timeout/error fallback, request-scoped credentials |
| `backend/randall/recolor/workflows.py` | Fixed stage ownership for single-costume recolors: Gemini acquisition with typed source evidence, receipt-driven Python setup through the normal executor, main-model creative edits/review; preserves approvals and checkpoints, with no AI requests for automatic setup |
| `frontend/src/vault/editors/materialPalette.js` / `useColorPalette.js` | Unified texture/material color samples, absolute hue/saturation groups, scoped analysis, reset and serialized save flush |
| `frontend/src/vault/editors/useMaterialColors.js` / `MaterialColorsPanel.jsx` | Session-scoped request/acknowledgement, save gating and dirty tracking for material controls shared by character and stage editors |
| `frontend/src/shared/lib/EditorContext.js` | Shared Texture Lab target, selection and explicit PNG apply requests; the existing conversation stays mounted |
| `frontend/src/randall/assistant/ModFileCards.jsx` | Compact file activity, generated/downloadable files and PNG application to the selected editor texture |
| `frontend/src/randall/assistant/StageModCard.jsx` / `stageNavigation.js` | Stage receipt previews and Edit; resolves old folder/new code receipts against current catalog and variants before navigation. Vault editing opens standalone; chat Edit requests the shared Stage Creator with Randall |
| `backend/randall/delivery/projects.py` | Project IDs/discovery, approved vanilla project creation and exact-target costume batch installs with stale-plan checks; no ISO export |
| `backend/randall/website/website.py` / `website_search.py` / `website_posts.py` | Public mod search (`website_search`), metadata previews and account-bound likes (`website_posts`), approval-bound downloads and unified vault import (`website`, with `website_exports`, `website_scope`, `website_receipts`) |
| `backend/randall/website/website_bulk.py` | Exact batch preparation, one download/safety approval, sequential imports and per-post progress with partial-success preservation |
| `backend/randall/website/website_artwork.py` | Match separately hosted CSP/stock images to costume DATs in downloaded archives |
| `backend/randall/website/website_safety.py` | Read-only Slippi preflight of downloaded costumes and supported nested archives before vault writes |
| `frontend/src/randall/assistant/WebsiteModCards.jsx` | Animated galleries, account hearts, and download/approval/ownership states within one card |
| `frontend/src/randall/assistant/websiteCards.js` | Consolidates post receipts so later tool results update the original card |
| `frontend/src/randall/assistant/transcript.js` | Merges polled download receipts without overwriting the SSE-owned reply or duplicating streamed tokens |
| `frontend/src/randall/assistant/ChatMotion.jsx` | Ozone-style typing bubble and gradual streamed text reveal |
| `frontend/src/randall/assistant/PortraitActivity.jsx` | Compact animated CSP status, portrait result, and visible render/image errors |
| `frontend/src/randall/assistant/ProjectToolCard.jsx` | Project review/receipts, costume portraits and direct Open project navigation |
| `frontend/src/randall/assistant/FileReadActivity.jsx` | Collapsed Ozone-style summaries for consecutive help searches, unique source titles/excerpts, and visible errors |
| `frontend/src/randall/assistant/DownloadReceipt.jsx` | Compact Added to vault receipts with exact imported CSPs and stock icons |
| `frontend/src/randall/assistant/DownloadApprovalDialog.jsx` | Compact confirmation with mod portrait cards and visible file inventory; search/paging for large packs |
| `frontend/src/randall/assistant/SlippiApprovalDialog.jsx` | Unsafe costume review with Fix, Add without fixing, and Cancel choices |
| `frontend/src/randall/assistant/VaultModCards.jsx` | Vault portraits and color variants with explicit Select for chat buttons |

`frontend/src/randall/chat/ChatUI.jsx` owns the Tracker and Nucleus chat shell, sidebar, header, input, and Patreon introduction. `backend/randall/assistant/approvals.py` owns expiring, call-bound approval grants; tool policies and transactional plan revalidation live in `randall/assistant/tools.py`.

### Skin Creator viewport controls

`vault/editors/useCanvasScale.js` owns a CSS-only scale/translation for
paint-canvas viewing (5% to 6400%). Its stable update callback keeps viewport
changes out of the texture-loading effect and undo history. Wheel zoom anchors
to the pointer; Space/middle/hand drag pans with window mouse-up/blur cleanup.
Fit follows ResizeObserver; manual zoom persists across panel resizing and resets
when texture ownership changes. Paint coordinates use the transformed canvas rect.
`shared/hooks/usePanelResize.js` exposes accessible separator props, clamps persisted
sizes, bounds pointer dragging to the editor, and cleans up listeners/body styles.
Skin Creator uses container queries so the workspace also adapts beside Randall.
Its 3D preview pans like Randall's workbench: `vault/editors/paintViewerPan.js` reads the
renderer's camera (`exportScene`) once a model is up and passes `useViewerInput` a `panStep`
(`viewerInput.cameraPanStep`), so a right-drag keeps the model under the cursor on both axes.

`randall/chat/visibleText.js` removes reasoning envelopes and streaming tag fragments
at presentation time for Tracker and Nucleus; stored text/tool offsets stay intact.


### Shared live stage rendering and editor

`Rendering/Models/StageScene.cs` loads map_head model groups, stage scale,
group/head lights and default joint/material animations. Both `--stage-render`
and `StreamingServer` use it. Cached texture indices are flattened across groups;
MatAnim frames and standalone root/bank images are included. Standalone roots
use synthetic TOBJs and must explicitly copy encoded bytes back to the root on
update. Camera and animation state remain presentation state. The streaming
server reuses its owned process, bounded command queue and frame protocol.

`SkinCreator.jsx` accepts a stageCode/variantId source via StageDetailView. It
uses the shared canvas/palette/undo controls and the normal Electron streaming
host. `/stage-editor/open` returns an opaque workspace ID and source path;
`/stage-editor/save` writes a unique new stage archive, retaining companion files,
with optional screenshot and metadata refresh. `shared/rendering/stage_editor.py` owns
workspace validation and copy saves; source hashes prevent stale edits.

`randall/recolor/stage_lab.py` provides stage_lab_open and stage_lab (inspection,
rendered frames, PNG export/replacement, recolor, camera, animation, save, close).
The open returns the first picture, labelled texture sheets and per-texture rows;
recolor batches exact-colour edits, reset_texture restores the opened state, and
greyscale (intensity) slots refuse colour, which a saved stage would drop.
Generated materials reach a stage through the costume tools (`generate_material`,
`skin_material`), which accept a Stage Lab session (`randall/recolor/lab_common.py`).
Scenery actions use `randall/assistant/stage_scene.py` and native `StageScenery.cs` to
inspect/preview selected meshes, copy a donor render tree, transform new scenery
instances and hide objects. Immutable file metadata carries instance lineage;
the live viewer is replaced only after the edited copy renders successfully.
Existing stage groups, joint indices, collision and stage logic are retained.
It owns at most two private ViewerSessions, separate from any human editor.
Image files use the existing immutable attachment store and chat cards. Neither
path exposes collision edits or ISO export; saves are marked Slippi-untested and
carry `has_screenshot` and `date_added`. Workspaces under storage/stage_editor are
pruned on each open (`stage_editor.prune_workspaces`: the newest ten and any younger
than three days stay).

Stage Creator palette analysis requests full-resolution PNGs through getFullTexture; it never recolors upscaled thumbnails. Idle Randall Stage Lab sessions close after fifteen minutes.

### Randall queue and steering

`randall/assistant/store.py` stores pending inputs separately from the transcript in the
chat SQLite database. Delivery moves inputs and the new answer into the transcript
in one transaction. Credentials stay on the active `Run`, never in the queue.
The reply worker drains FIFO after normal completion; Stop/errors leave the queue
paused. Send now promotes a visible batch and delivers it oldest first at a safe
provider/tool boundary without terminating running native tools. Completed tool
receipts, checkpoints and visual evidence carry into the continuation. Direct
download workers keep separate cancellation.

`PendingMessages.jsx` ports Ozone's `QueuedPrompts` and desktop overflow menu;
`QueuedPrompts.css` ports the in-thread bubble overrides and `QueueIcons.jsx` the
actual SVGs. The last bubble sends the batch; Edit removes a pending item only
after server acceptance and restores its text/attachments into the composer.
SSE owns the streamed answer while polling merges independent receipts.
