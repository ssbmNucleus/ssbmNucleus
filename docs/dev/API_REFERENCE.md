# API Reference

The desktop backend binds to loopback. Electron reads the actual port from
`BACKEND_PORT` at startup. Send the per-launch `X-Nucleus-Token` on API
requests and `{token}` in Socket.IO's connection auth. GET and HEAD media
URLs can use `_nucleus_token`. A small public icon and media surface uses
the rules in [Backend architecture](ARCHITECTURE.md#32-blueprints-http-surface).
Window-owned approvals and settings also require the window's
`X-Nucleus-UI-Key`. The project generation goes in `X-Nucleus-Project`
when the request targets the project displayed in the window.

## Blueprint Summary

List the registered rules with Flask. From the repo root in PowerShell, using
the development Python environment:

```powershell
$root = New-Item -ItemType Directory -Force app/scratch/api-reference
$env:NUCLEUS_ALLOW_DEV_DATA_ROOT = '1'
$env:NUCLEUS_DATA_ROOT = $root.FullName
$env:NUCLEUS_WORKER = '1'
$env:NUCLEUS_NUCLEOME = '0'
python -m flask --app app/backend/app.py routes
```

This imports the backend without serving HTTP. Turning off the Tracker gate
suppresses the animation download. Tracker rules still appear because their
gate runs before request dispatch. Other gates can omit whole blueprints.
Use the printed endpoint name to find its Flask handler and current request
and response fields. The development harness accepts a JSON body or multipart
input where that handler does. [Harness REST tool](MCP_SERVER.md)

| Surface | Route modules |
|---|---|
| Vault library, import, backup, menu assets, Extras and custom content | [vault/routes](../../app/backend/vault/routes) |
| Open project, install, export, in-game tests and menu layout | [projects/routes](../../app/backend/projects/routes) |
| Publishing | [upload/routes](../../app/backend/upload/routes) |
| Replay index, watch, stats, cloud, shares and Combo Video | [tracker/routes](../../app/backend/tracker/routes) |
| Assistant chat and Tracker coach | [randall/routes](../../app/backend/randall/routes) |
| Unlocked client library, launch, accounts and game reports | [play/routes](../../app/backend/play/routes) |
| Setup, assets, jobs, accounts, tools, notices, viewer and MCP | [shared/routes](../../app/backend/shared/routes) |

Vault and Projects attach their routes to the same blueprint for bundles,
Gecko codes, custom fighters and stages, DAS, Extras, menus and xdelta. Look
in both packages. Randall's coach attaches to Tracker's `nucleome` blueprint.

### Skin texture saves

Send `paintEdit: true` with `character` and `costumeId` to `POST /api/mex/viewer/paths-vault`.
The response adds `skinEdit` with `name`, `revision` and `can_undo`, or a copy-only `reason`.
`POST /api/mex/storage/costumes/textures` accepts multipart `character`, `skinId`,
`revision` and `mode`. Use `overwrite` with a `dat` file, a `partner` file for Nana
and optional custom fighter `poseName`. Use `undo` without files. Both return the
new revision and Undo availability. A stale revision returns 400. New copies
continue through the regular import or custom character skin endpoint.

### Skin sound packs

`/api/mex/storage/costumes/sound-pack?character=…&skinId=…` reads and edits a Vault costume.
GET returns the expected bank and the attached pack (or null), including clip indices, sample and
script IDs, groups and names. Add `clip=<index>&source=vanilla` or `source=pack` for a WAV.
POST accepts a multipart `file` (.ssm or ZIP with one .ssm) or `pack` (a Vault sound pack ID).
DELETE removes the attachment. Both return the updated state. A rejected upload returns 400
and leaves the archive intact.

### Character Creator

The pencil on a saved Vault fighter opens Moves & hitboxes.
`GET /api/mex/custom-characters/<slug>/creator` reads the packaged fighter's
actions, direct hitboxes, animation entries, bones and cues. POST to the same
path with `{name, revision, changes: [{action, hitbox, field, value}]}` to
save a new Vault entry. Use the revision from GET, the action index and the
zero-based hitbox ordinal in that script. Shared scripts change together.
POST with `mode: "overwrite"` and the same revision and changes to keep the
current name and Vault slot. This replaces only fighter.zip and the loose
Echo recipe when present. One backup per slug lives under
`storage/creator_backups/`, outside full fighter exports. GET reports
`can_undo` only while the saved package and loose recipe still match.
POST `{mode: "undo", revision}` to restore the previous files. The screen
uses the existing character export and sends `mod_type=fighter_zip` to
`POST /api/mex/import/file` so the picker rejects standalone skins before import.
After an interrupted write, opening the editor or exporting resolves the pending
backup against the committed package. Deleting the fighter removes its backup. Paired
Climbers are recipes rebuilt at install time and cannot keep manual edits.
## Skin Creator model editor

**Edit model** opens the saved costume independently of Paint. Saving uses
Blender 4.3.2 from Model import tools or `RIGSWAP_BLENDER4`. Blender runs
the bundled `vault/model_blender.py` script in scratch before any import.
Only edited polygon chains and their referenced vertices are added to the
original model, keeping untouched geometry in the game's compact encoding.

* `POST /api/mex/model-editor/open` takes `character` and `skinId`. It returns
  the skin revision, same-fighter donors and HSDRaw meshes in bind pose.
  For Ice Climbers, send the same `member` (`Popo` by default or `Nana`)
  on open, donor open and save. The revision covers both costumes.
  Mesh indices include low-detail and alternate objects. A mesh's
  `label` comes from the texture map or position. Its `copies` list
  identifies low-detail meshes sharing image data and overlapping the main
  mesh. Unmatched low-detail pieces stay separately editable. Meshes with
  the same `texture` draw one image.
* `POST /api/mex/model-editor/save` also takes `revision`, a new `name`, and
  `edits` with `index`, uniform `scale`, XYZ `move` and optional `hidden` or
  `swap`. Send only the main edit for linked parts. The server applies it to
  each copy around the main pivot. Swaps require `donorId` and `donorRevision`, matching object slots,
  skeletons and one texture without a palette. A swapped mesh that shares its
  image with one left alone gets its own copy. Returns the costume import result with
  `skin_id`. A hidden object keeps its slot but has no drawable faces in the
  saved copy. Reopen the original to recover it.

## Project and build changes

- `GET /api/mex/status` returns the open project's generation. The generation
  changes when the project opens or closes. Project-bound requests using an
  old generation receive 409 `project_changed`.
- `POST /api/mex/project/open` takes `{projectPath}`. Recovery and the
  MexCLI read must finish before the app switches to the new project.
- `POST /api/mex/project/create` takes `{isoPath, projectDir, projectName}`.
  The Projects page sends `starterCodes: true`. Scratch builds can omit
  starter codes. [Now Playing](NOW_PLAYING.md)
- ISO export is a job. Keep its artifact ID for the Save or Download step.
  `/api/mex/shutdown` returns 409 with `deferred` while a critical operation
  owns the export or commit. Wait for it to finish before retrying.

## Jobs Blueprint

Use the `job` socket event with `GET /api/jobs` after reconnecting. The
record's `owner` identifies the backend process. `seq` orders records
within that process. The state is `queued`, `running`, `done`,
`failed`, `cancelled` or `interrupted`.

| Call | Contract |
|---|---|
| `GET /api/jobs` | Returns `{success, owner, jobs}`, newest first. Filter with `kind` and `active=1`. Unseen interrupted jobs from earlier runs can appear. |
| `GET /api/jobs/<job_id>` | Returns one record from memory or disk. |
| `POST /api/jobs/<job_id>/cancel` | Requests cooperative stop. `stopping` is false after the job has begun its final commit or exited. |
| `POST /api/jobs/<job_id>/seen` | Acknowledges an ended job so an interrupted result drops out of the list. |

Jobs own their temporary paths. An automated in-game recording that stops
while waiting for Dolphin ends without a partial verdict. A Watch session
ends with the same outcome as the playback window's Stop action. Interactive
tests also send `test_progress`, `test_complete` and `test_error`
over the socket.

## Import Blueprint

`POST /api/mex/import/file` accepts multipart `file`. Repeating the
field groups files into one import, which matters for image packs. Loose
files and supported 7z/RAR archives become ZIPs before content detection.
Container imports process inner archives as a batch, preserve partial
successes and report inner failures. Use returned costume IDs to find newly
created entries.

- For `choice_dialog`, resubmit the same upload with the selected option's
  `hints` as form fields.
- For `slippi_dialog`, use `slippi_action=fix` or `import_as_is`.
- For duplicates, `duplicate_action=skip` skips matching items and imports
  the rest. `import_anyway` retries with copies enabled.
- `mod_type` supplies an explicit import kind. Some Extras kinds also need
  `character` and `effect_type`.

`GET /api/mex/import/website-archive` is the desktop handoff. Send `url`,
optional type and filename. It streams an archive after transfer and archive
validation. The backend shares those limits with Randall's website flow.
[Import handlers](../../app/backend/vault/routes/import_unified)

## Vault Backup Blueprint

Local Vault backup and selected skin export live in
[vault_backup.py](../../app/backend/vault/routes/vault_backup.py).
See [Vault SQLite migration](VAULT_SQLITE_MIGRATION.md) for recovery and
the JSON/SQLite relationship.

### POST /api/mex/storage/restore

Upload the backup as multipart `file` with `mode=replace` (default) or
`mode=merge`. The response's `restore_id` identifies the job to follow.
The restore job validates and stages the archive before swapping the Vault.
It keeps local credentials and device state. Incoming Tracker records pass
through an allowlisted restore.

## Menus Blueprint

Vault owns the menu library. Projects owns install, restore, layout and build
changes. Custom grid changes carry stable icon identities and account for
L-load alternates tucked behind their base. For slot and asset rules, see
[Menus system](MENUS_SYSTEM.md) and [L-load](L_LOAD.md).

## Test In Game Blueprint

Manual testing and automated captures share the same Dolphin ownership
boundary. A manual session has a session ID for input, status and stop.
Capture and test jobs use the jobs API, and interactive sessions emit the
socket events listed above. Use the matching session ID when combining job
and socket progress. [In-game testing](INGAME_TESTING.md)

## Tracker Blueprint (`nucleome_bp`)

Tracker uses the historic `/api/nucleome` prefix. The same name identifies
its database and gate. The cloud Vault uses a second gate. Replays, stats,
combo scanning and watch sessions exchange local replay IDs. Share URLs and
remote upload status are separate data.

- `/replays` and `/replays/months` include games without connect codes. Use
  `result=offline` for just those games, `date=YYYY-MM-DD` for the recorded day
  or `month=unknown` for undated games. `/replays/facets` accepts `scope=browser`
  to include offline characters or `scope=library` for the full range picker.
  Personal stats count games under your codes unless `source` says otherwise: `online` (default), `offline`
  (games without codes with `games.me_port` set) or `all`, on `/stats`, `/deep/start` (body), `/deep/status`,
  `/deep/pack`, `/deep/baselines` and `/replays/facets`. `/stats` also answers
  `offline_games: {marked, unmarked}`. The editor uses `/combos?mine=clips`
  for personal and offline clips. `/combo-video/replays` accepts `my_char`, `opp_char`,
  `stage` and `month` across the whole index.
- Games with a CPU or fewer than two people (`indexer.PRACTICE_GAME_IDS`) are left out of `/replays`,
  `/replays/months`, `/replays/facets`, `/combos`, the `/combos/status` combo count and
  `/combo-video/replays`. `practice=1` includes them. They are still scanned and uploaded.
- `/combos?sort=best` orders by the highlight score (`tracker/combos/highlight.py`) and gives each combo `score`
  (null until ranked) and `score_why`. It and `/combos/status` start the `combo_rank` job when stored combos need it.
- `POST /replays/me` `{marks: {game id: port or null}}`: which player you were in games with no
  connect codes (`games.me_port`). Marking one game answers `similar`, more games to mark
  (`practice: true` when the list shows practice games). The AI tool `mark_my_games` marks by description
  through the same function and emits `tracker_games_marked` `{count}` on the socket.
- Watch Lite uses finalized replay frames and derives playback from the
  original replay where available. [Replay wire contract](raw-slp-vault.md)
  and [Watch Lite derivation](lite-deriver.md) describe the cross-client formats.
- A cloud activity page has separate exclusive cursors for upload days and
  share IDs. Account changes invalidate in-flight account-bound requests.
- Watch with Mods starts a job and returns a capture session when available.
  Use the Watch stop route or the job cancel route for the active session.
- A watch of one whole replay with no recording sets `seekable` in its job's
  `extra`. `GET /api/nucleome/watch-mods/position?job_id=` returns
  `{first, last, frame, seeking, live}` in Slippi frames, and
  `POST /api/nucleome/watch-mods/seek` takes `{job_id, frame}`. Both answer
  404 for another or an ended watch. A seek rewrites the playback Dolphin's
  comm file, and `frame` stays at the target until Dolphin plays it.
  [tracker/replays/seek.py](../../app/backend/tracker/replays/seek.py)
- Combo Video has a separate blueprint. Clip renders and final renders have
  separate jobs. The editor's quick MCP export lets the app window claim the
  request and report encoding, muxing and completion.
  [App MCP Tracker tools](APP_MCP.md#tracker)
- Combo Video timeline entries and `POST /api/nucleome/combo-video/clip-renders`
  accept `recorder: "unlocked"` for a clip below 1×. With the game camera
  and vanilla look, the cache key includes the recorder, speed and beat
  nudges. `POST /api/nucleome/combo-video/clip-renders/status` reports
  `unlocked_available` when it checks slow clips and `unlocked_block` for
  each indexed slow clip (null when eligible). A rendered clip's
  `recorder: "unlocked"` marks footage already at its edit speed. A
  `fallback` note accompanies ordinary Dolphin footage if Unlocked failed.
  The local client advertises support in its `record_video` capability
  (also reported under `features` in Unlocked client status).
- A clip's Path camera (`{mode: "path", keyframes: [{frame, x, y, distance,
  yaw, pitch, fov}]}`, replay frames) is turned into a camera per frame by
  one function, `camera_path.table`. The real render hands that table to the
  tracked camera's hook, and the editor's preview asks for it with
  `POST /api/nucleome/combo-video/camera-path`
  `{camera, start_frame, end_frame, game_id}`, which returns `{first, cameras: [[eye
  x, y, z, interest x, y, z, fov], ...]}`, one row per frame of the range.
  A keyframe that fits or follows the fighters (set by an AI over MCP) is
  solved from the clip's replay first (`framing.path_table`); without its
  `game_id` such a path answers 400.
  [combo_video/camera_path.py](../../app/backend/tracker/video/combo_video/camera_path.py),
  [combo_video/framing.py](../../app/backend/tracker/video/combo_video/framing.py)

## Unlocked replay

- `GET /api/play/replay` returns `available` and `reason`. When available,
  `replay_speeds` contains `["1", "0.5", "0.25", "0.2", "0.1"]` if the installed
  viewer supports `--replay-speed`, or an empty list for older viewers.
- `POST /api/play/replay` takes `{path, speed?}` from the app window and returns
  a `job_id` for the `play_launch` job. `path` must be an indexed local replay.
  `speed` accepts the listed strings or equivalent JSON numbers. An invalid
  value returns 400. The speed flag is passed only if the executable selected
  for the launch supports it. Omitting `speed` uses the viewer's default.

## Assistant chat

`POST /api/assistant/chat` streams SSE. The first `started` event supplies
the reply's message ID. `turn_done` settles that reply. The same stream can
deliver more queued inputs. Only `done` closes it. Tool receipts include
server-generated IDs and timing, and the chat transcript remains available
after disconnect.

- Attach files through `POST /api/assistant/files` and send returned file
  IDs. Uploaded companion assets need to travel together in an archive.
- Retrying a pending input uses its server-stored content and fresh
  per-turn credentials. Queue edits and approvals are separate requests.
- A direct website download can coexist with a provider reply. Approval
  applies to the exact prepared items. Unknown or expired approvals must
  be reviewed again through the app window.

See [Randall](RANDALL.md) for task selection, approval and workflow details.
See [App MCP](APP_MCP.md) for the JSON-RPC tool interface.

## Electron viewer and data location

The preload's viewer and storage commands use IPC. The viewer session ID
guards against one view closing another view's renderer. Each frame needs an
acknowledgement even when dropped. The storage move runs during startup with
the app and backend stopped. See [Viewer streaming](VIEWER_STREAMING.md)
and [Storage location](STORAGE_LOCATION.md).
