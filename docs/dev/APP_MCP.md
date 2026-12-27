# Nucleus as an MCP server (the user's own AI)

SSBM Nucleus serves Randall's tools over MCP, so a person with only the installed app can connect Claude Code,
Claude Desktop, Codex or OpenCode and let that AI work on their vault, website downloads and builds. This is a product
surface. The private developer harness `melee-harness` (`tools/harness/harness_mcp.py`, [MCP_SERVER.md](MCP_SERVER.md))
is a different server; the app only forwards two of its tools (below).

It ships with the assistant (`NUCLEUS_ASSISTANT`, the `randall` package): in every build since 0.9.0, stable
included. A build that holds the assistant back (ARCHITECTURE §7) keeps the endpoint and answers every request
with a clear JSON-RPC error.

## Pieces

| Piece | File | What it does |
|---|---|---|
| Endpoint | `app/backend/shared/routes/mcp.py` (`mcp_bp`) | `POST /api/mcp`: one JSON-RPC 2.0 message in, plain JSON out (streamable HTTP without SSE; 202 and no body for notifications and client responses). GET/DELETE answer 405. The backend token (`X-Nucleus-Token`) is checked like every `/api/` route. Assistant off: error `-32001` "This build of SSBM Nucleus has the assistant switched off ...". Always registered; imports `randall.mcp` only behind `gates.enabled('assistant')`. |
| Server | `app/backend/randall/mcp/server.py` | `initialize` (echoes 2024-11-05, 2025-03-26 or 2025-06-18, else 2025-06-18; serverInfo `ssbm-nucleus`; capabilities.tools; instructions), `ping`, `tools/list`, `tools/call`. A tool failure is an `isError` result, never a 500. |
| Randall's tools | `randall/mcp/randall_tools.py` | `tools.REGISTRY` ∩ `tools.SCHEMAS`, same descriptions and parameters, through `tools.prepare` and `tools.execute`. |
| Model import | `randall/mcp/model_jobs.py`, `randall/model_import/chat/ask_checks.py` | `import_model`, `fix_import`, `job_status`, `answer_import`, `cancel_import` over `core.jobs` jobs (kind `mcp_model_import`); the caller answers rigswap's AI asks. |
| Import by eye | `randall/mcp/port_tools.py`, `import_job.bench`/`can_port`/`change(port=True, wear=...)` | `port_guide`, `port_wears`, `port_wear`, `port_look`, `port_change`, `port_build` over rigswap's porting bench (`rigswap/bench`, run as `python -m rigswap.bench.porter`). Listed only when the rigswap in use has it. |
| Import chip | `app/frontend/src/randall/assistant/McpImportChip.jsx`, `mcpImport.js` | While an `mcp_model_import` job runs, a chip in the app header (and in the fullscreen skin editor's header, which hides it) says what the AI is importing, with Cancel (below). App.jsx reads the vault again when one ends with a costume saved. |
| Collection and builds | `randall/mcp/build_tools.py`, `menu_grid.py` | The app's own Import, Install, music and Export buttons: each tool runs the route handler behind its button in-process, pinned to the build named (below). `menu_grid.py` is the window's select-screen re-fit, ported. |
| Slow calls | `randall/mcp/calls.py` | A call not done within 45 s is answered with `{job_id: "call-...", status: "running"}`; `job_status` returns its result later (kept 1 h, newest 64). |
| Images | `randall/mcp/content.py` | Pictures a tool makes (portraits, Skin/Stage Lab renders, vault skin cards, at most 8) go out as MCP `image` content beside the JSON text. |
| Creation toolkit gateway | `randall/mcp/toolkit.py`, `toolkit_schemas.py` | `native_port` and `stage_workbench`, forwarded to a source checkout (below). |
| Vault refresh | `randall/mcp/window.py` (`vault_changed`), `randall_tools.call`, `build_tools.call`, `app/frontend/src/randall/assistant/mcpImport.js` (`useMcpVaultChanged`) | Any other tool whose reply says `vault_changed` (a Stage Lab or Skin Lab save, a website download, an imported file) emits `mcp_vault_changed` on Socket.IO, and App.jsx reads the vault again, as after the same tool in Randall's chat. Before 0.9.0 only model imports did, so a stage the AI saved showed after a window reload. |
| Window questions | `randall/mcp/window.py` (`confirm`), `GET`/`POST /api/mcp/window/confirmations[/<id>]`, `app/frontend/src/randall/assistant/mcpAccount.js` (`createMcpConfirmWatcher`) | A question only the person in the app may answer (below: connecting a creation toolkit). The backend posts it, emits `mcp_confirm` on Socket.IO and waits; App.jsx shows it with `appConfirm` (Allow / Deny) and sends the answer. Both routes need the window-only key `X-Nucleus-UI-Key` (`core/ui_channel.py`, the same check as the build-change approval card), so the AI client, holding only the backend token, can neither read nor answer one. |
| Network paths | `core/path_safety.py` (`is_network_path`, `local_path`), `server.call_tool` | No argument of any tool may be a network path (`\\host\share`, `\\host@SSL\...`, `\\?\UNC\...`, `\\.\...`, the NT namespace `\??\...`, `//host/...`, `file://host/...`, with either slash): `call_tool` refuses it before the tool runs, since opening one offers the user's NTLM hash to that host and running a program from one runs the host's code. `attach_file`, `import_to_vault`, `import_model`, `save_build_iso`, `test_in_game`'s ISO and Dolphin paths, the toolkit folder (also a saved one, and the pictures its results name) and the window's Dolphin folder go through the request-path gate `local_path` themselves: a drive-letter absolute path (a POSIX absolute path off Windows), nothing relative. A mapped drive letter is allowed. The HTTP routes use the same gate: `app.py` refuses a request whose JSON, form or query string has a path key (`path_safety.REQUEST_PATH_KEYS`: `slippiPath`, `vanillaIsoPath`, `isoPath`, `kitPath`, `gccBin`, `destination`, ...) that fails it, with 400 `not_a_local_path`. |
| Discovery file | `app/electron/mcp/discovery.js` | `<userData>/mcp-endpoint.json` = `{"url":"http://127.0.0.1:<port>/api/mcp","token":"<backend token>","pid":<main pid>}`, written by `main.js` once the backend is up, removed on quit (by the process that wrote it). userData is per user. `NUCLEUS_MCP_DISCOVERY` moves it (tests). |
| Relay | `app/electron/mcp/relay.js` | `SSBM Nucleus.exe --mcp`, handled at the top of `main.js` before the single-instance lock, windows and updater. The Electron process only finds the discovery file and runs `relay.js` again as a plain Node process (`ELECTRON_RUN_AS_NODE=1`, stdio inherited), then exits with it: on Windows the Electron browser process cannot read stdin (its `process.stdin` ends at once). The relay is a stdio MCP server: newline JSON-RPC in, POSTed with the token, one JSON line out; notifications get nothing back. No app running (no file, or its pid is dead): it starts the same exe without `--mcp` (on Linux the AppImage file, not the relay's own mount: `shell/stable-executable.js`), detached, and waits up to 90 s for the file; if none comes every request gets `-32002` "SSBM Nucleus is not running ... Open SSBM Nucleus". Connection refused or 401 (the app restarted): it finds the new endpoint. Console output goes to stderr; only JSON-RPC reaches stdout. Exits when stdin closes. `NUCLEUS_MCP_NO_LAUNCH=1` turns the auto-start off. |
| AI usage | `randall/mcp/credits.py`, `POST /api/mcp/account`, `app/frontend/src/randall/assistant/mcpAccount.js` | Whose usage AI calls spend: the signed-in person's, as in the chat (below). |
| Settings card | `app/frontend/src/settings/McpSection.jsx` (+ `mcpCommands.js`) | Settings > AI > "Connect your own AI (MCP)", only when `ASSISTANT_ENABLED`. Copyable commands from `window.electron.getMcpLaunch()` (`mcp:launch` in `electron/ipc/system.js`: the app's own executable, plus the app folder in a checkout). On Linux that is the AppImage file (`$APPIMAGE`), never `process.execPath`, which inside an AppImage is its `/tmp/.mount_*` FUSE mount and is gone when the app quits (`electron/shell/stable-executable.js`); a macOS `.app` gives the binary inside the bundle. |
| Problem reports | `randall/mcp/report_tools.py`, `randall/reports/problem_report.py`, `GET /api/mcp/window/problem-reports`, `POST .../<id>/review`, `POST .../<id>/discard`, `app/frontend/src/randall/assistant/McpProblemReports.jsx`, `problemReport.js` | `report_problem` assembles a report for the developer on this computer and sends nothing; the person reads it in the window, ticks what goes, and sends it through "Report this chat"'s own submit, or discards it (below). |
| Tracker tools | `randall/mcp/tracker_tools.py` (registration), `tracker/mcp/` (replay data), `tracker/video/combo_video/mcp_tools.py`, `mcp_light.py`, `transitions.py` (Combo Video), `randall/coach/mcp_tools.py` (the coach's analyses) | Each family lives with its feature and is listed, callable and imported only while its gate is on: `nucleome` (the Tracker), `combo_video`, `randall` (the coach). Below, "Tracker". |
| Combo Video window | `app/frontend/src/tracker/mcpComboVideo.js`, `tracker/video/mcpLightExport.js`, `POST /api/nucleome/combo-video/mcp-light/<job>` | The window draws a quick export the AI asked for (`mcp_combo_video_light`), and the open editor reloads a project the AI changed (`mcp_combo_video_changed`). |
| Frozen build | `tools/build/mex_backend.spec` | `collect_submodules('randall.mcp')` and `('tracker.mcp')` under `ASSISTANT_SHIPS`, Combo Video's MCP modules when it ships. Nothing imports `tools/`. |

## Connecting

Installed (the card shows these with the real path):

```
claude mcp add --scope user nucleus -- "C:\Users\<you>\AppData\Local\Programs\SSBM Nucleus\SSBM Nucleus.exe" --mcp
codex mcp add nucleus -- "C:\...\SSBM Nucleus.exe" --mcp
```

`--scope user` makes it available in every Claude Code project (the default scope is the current folder only).
Claude Desktop, `claude_desktop_config.json` (Settings > Developer > Edit Config):

```json
{"mcpServers": {"nucleus": {"command": "C:\\...\\SSBM Nucleus.exe", "args": ["--mcp"]}}}
```

In OpenCode, save the copied JSON as `opencode.json` in the project folder or merge the `nucleus` entry into the
existing `mcp` section in `opencode.json` or `opencode.jsonc`. Run `opencode mcp list` there to check the connection.

```json
{
  "mcp": {
    "nucleus": {
      "type": "local",
      "command": ["C:\\...\\SSBM Nucleus.exe", "--mcp"],
      "timeout": 100000
    }
  }
}
```

The timeout allows for the relay's cold start. The card uses the V1 shape, which V2 also reads. A native V2 config
can put the entry under `mcp.servers` and use `timeout.catalog` and `timeout.execution` for the two timeouts.
[OpenCode MCP setup](https://opencode.ai/docs/mcp-servers/), [OpenCode V1 migration guide](https://opencode.ai/docs/migrate-v1/#mcp-servers).

From a checkout: `app/node_modules/electron/dist/electron.exe <checkout>/app --mcp`. Talking to the endpoint
directly (no relay): POST to the discovery file's `url` with `X-Nucleus-Token: <token>`.

The AI client starts the relay when it starts, and the relay starts Nucleus if it is not running, so opening
Claude Desktop opens Nucleus. A cold start can be longer than a client's connect timeout (Claude Code:
`MCP_TIMEOUT`); the client then shows the server as failed until it reconnects.

Electron's browser process writes one empty line (CRLF) to stdout on Windows as it starts, before any app code
runs (Electron 44.10.2; no flag or `ELECTRON_NO_ATTACH_CONSOLE` changes it). So a client reading `--mcp` sees one
blank line before the first JSON-RPC message. The MCP TypeScript SDK's stdio client (1.25.2, checked live against
`--mcp`) passes it to its error handler ("Unexpected end of JSON input") and goes on; other clients (Codex) were
not checked. Starting the relay without the browser process avoids it:
`ELECTRON_RUN_AS_NODE=1 "<exe>" "<resources>\app.asar\electron\mcp\relay.js"` runs the relay directly (Node mode
reads scripts inside app.asar), but then `NUCLEUS_MCP_RELAY_FILE` must name the discovery file, since only the
Electron process knows userData.

That browser process shows nothing, but Chromium in it still started a GPU process and opened its disk caches in
the session folder, which is the running app's userData: the 0.9.0 smoke test's relay printed "Unable to move the
cache: Access is denied" and "Gpu Cache Creation failed: -2" to the client's stderr. Before ready,
`relay.quietChromium` turns off hardware acceleration, the GPU, the shader and HTTP caches, and points
`sessionData` at a folder of the relay's own, `%TEMP%\ssbm-nucleus-mcp\<pid>` (userData, where the discovery file
is, stays the app's). Chromium still holds that folder as the relay exits, so each relay sweeps the folders of
relays that have ended (`tests/electron/mcp-relay.test.js`; checked live 11-19: two dev relays at once on one
userData, stderr empty).

## Tools

`tools/list` gives 78 tools with every feature on (annotations in brackets: RO read-only, D destructive, W open
world). A checkout without the Tracker coach (the public source drop) has no `tracker_analysis`, so there
`tools/list` gives 77 tools; a build with Combo Video or the Tracker switched off lists fewer ("Tracker" below). Six more, the `port_*` tools, are listed where rigswap can put an import right by eye ("can_port").

Randall's: `search_vault` [RO], `inspect_mod` [RO], `present_vault_skins` [RO], `search_docs` [RO],
`search_website_mods` [RO W], `inspect_website_mod` [RO W], `download_website_mod` [W, approval],
`download_website_mods` [W, approval], `list_projects` [RO], `inspect_project` [RO], `create_project` [approval],
`install_project_mods` [D, approval], `preview_portrait`, `organize_skins` [D, approval], `generate_material` [W],
`skin_material`, `skin_lab_open`, `skin_lab`, `stage_lab_open`, `stage_lab`, `hsdraw_capabilities` [RO],
`open_vault_file`, `open_vanilla_file`, `inspect_mod_file` [RO], `unpack_mod_file`, `hsdraw`, `save_mod_copy`,
`test_in_game`, `create_clone_character`, `deliver_to_game` [D, approval], `undo_delivery` [D],
`mark_my_games` (listed only while the Tracker is on; "Tracker" below).

MCP-only: `undo_organization` [D] (the Undo button on an organize card), `attach_file` (an absolute file path
becomes a chat file id, what dropping a file in the chat does), `import_model` [W], `fix_import` [W],
`job_status` [RO], `answer_import`, `cancel_import`, `search_vault_stages` [RO] (the vault's stage skins by stage with their `variant_id`s, and
every stage code: what the chat's stage picker gives it; `search_vault` is costumes only), `game_screenshot`
[RO] (a picture of a running `test_in_game` play session's own Dolphin window, by its session_id: the chat
shows that session in its panel instead), `native_port`,
`stage_workbench`, `toolkit_tools` [RO], `toolkit_call` [W], `connect_creation_toolkit`, `creation_toolkit_status`
[RO], `report_problem` (a report the user sends from the window, below; the call sends nothing),
`problem_report_status` [RO].

Tracker (MCP-only, below): `tracker_stats` [RO], `tracker_games` [RO], `tracker_game` [RO], `tracker_deep_stats`
[RO], `tracker_combos` [RO], `tracker_moments` [RO], `tracker_analysis` [RO] (the coach), `combo_video_projects` [RO],
`combo_video_project` [RO], `combo_video_hits` [RO], `combo_video_song` [RO], `combo_video_positions` [RO],
`combo_video_preview` [RO], `combo_video_edit`, `combo_video_add_song`, `combo_video_render`, `combo_video_frames`
[RO]; `job_status` follows the renders.

Collection and builds (MCP-only, below): `import_to_vault`, `search_vault_mods` [RO], `install_stage_skin` [D],
`install_custom_characters` [D], `install_custom_stages` [D], `install_extra` [D], `inspect_project_stages` [RO],
`get_music_playlist` [RO], `set_music_playlist` [D], `add_music_track`, `export_build`, `save_build_iso` [D].

Not offered: `set_website_mod_like` (needs the account sign-in only the window holds; the chat hides it too
without one).

MCP-only arguments for what the chat takes from the window: `choice` on `download_website_mod(s)` (`fix` or
`import_as_is`) and `slippi` on `download_website_mod`; `vanilla_iso_path` on `test_in_game` (defaults to the
one the backend knows). The Dolphin `test_in_game` starts is never an argument (security review 11-19, M1): it is
the folder in the shared Settings record, or Slippi Launcher's own `netplay` folder
before a folder has been configured. Older desktop windows can still use
`POST /api/mcp/window` to save their folder to the shared Settings record.
Writes require the window-only key and accept a local path or null to clear the record.
`test_in_game`
notes say the game opens in its own Dolphin window, not "the panel on the right". A few descriptions get an `[MCP]` note:
`stage_lab_open` lists the legal stage codes, and `stage_lab` says how to read identify's `area` (largest
share over two views; go by the game camera for what a player sees), that a spot with no id is one the id picture
cannot read (FD's sky is vertex colours under fog and additive blending), not one with nothing to edit, and to
check the render before describing it (the 11-18 user test recolored FD's side walls and called the sky purple).

`stage_lab` takes the argument shapes a client sends one step from its own (while filming 0.9.0 an AI's three
`recolor` calls were all refused for their shape, and the error did not say which one it wants). Before the call
is checked, `tools.prepare` runs `tools.reshape` over the schema (`tools.RESHAPE`, `stage_lab` only): a JSON
string where an object, list, number or boolean goes is decoded (`"edits": "[{...}]"`, `"camera": "{...}"`), one
item where a list goes is wrapped (one edit object, `texture_indices: 4`, one `[x, y]` point), and a one-item list
where one whole number goes is unwrapped (`texture_index: [3]`). Then `stage_lab.recolor_args`: a `recolor` with
its colour at the top level for several textures (`texture_indices`, or a list in `texture_index`; before this it
silently recolored the whole stage), or with an edit's own fields beside one `texture_index` (`set_hue`,
`set_saturation`, `mask`), becomes one edit per texture, and an edit naming `texture_indices` is split the same
way. A material colour (`set_material`, and its `apply` kind) also takes `#rrggbb` and `[r, g, b]`, which keep the
field's own alpha, and `[r, g, b, a]` (`materials.rgba_hex`). What is still wrong is refused with the shape the
action takes and an example (`stage_lab.RECOLOR_SHAPE` / `APPLY_SHAPE`, also added to `prepare`'s
unknown-parameter refusal), and the schema says it too: the `recolor` line of the description, and the `edits`,
`texture_index`, `texture_indices` and `value` parameters (`tests/backend/test_stage_lab_shapes.py`).

The chat's own words that are wrong over MCP are replaced in `tools/list` (`randall_tools.REWORD` and
`PARAM_REWORD`; a test checks each old text is still in the chat's schema): `skin_lab`/`stage_lab`'s `name` and
`save_mod_copy` say a result is saved "when the turn ends" (there are no turns: over MCP a Skin Lab result is
exported and passed to `save_mod_copy`, a Stage Lab one is kept with `action=save`; the preview.36 test AI
trusted the parameter and saved nothing), and `test_in_game` says not to poll and that it cannot see the game.
Over MCP `test_in_game action=status` takes `wait_seconds` (at most 40, under the 45 s call limit): it repeats
the status, outside the turn lock, until the session plays or ends. `job_status` with a play session's id does
the same (`randall_tools.is_game_session`/`game_status`), since that is where a client waits for everything
else.

### Approval mapping

In the app an approval tool (`download_website_mod`, `download_website_mods`, `create_project`,
`install_project_mods`, `organize_skins`, `deliver_to_game`) shows a preview card and runs after the click. An MCP
client asks its user before each tool call, and that ask is the approval: the call is prepared and applied in one
go through the card's own path (`tools.prepare` -> `approvals.Grant(fingerprint, choice)` -> `tools.execute`).
`choice` picks one of the card's options (default: the option the card preselects; an option the card does not
offer is refused). The result carries `approved` (`title`, `description`, `question`, `consequence`, and `choice`
and `offered` when the card had options). A website download's safety review is answered "approved" with the
chosen action, as a click would.

### Jobs

- `import_model {source, fighter?, name?, untextured?}`: `source` is an absolute path to a model file on this computer: a
  .zip, or a file the importer reads (`import_job.SOURCES`: the chat's model kinds from `shared/mod_files.py`,
  FBX included, but not SMD). It checks the file, then the model import tools: a packaged app whose tools (Blender
  and rigswap's Python, a download in Settings > AI > Model import tools) are missing, downloading or out
  of date answers at once, not `isError`, with `{status: 'needs_tools', tools: {state, download_bytes, needed_bytes,
  disk_bytes}, warning, next}` (`next` gives the size and this platform's sources, the Settings card's:
  python-build-standalone on macOS and Linux), starts nothing and never downloads them itself (`fix_import` too). Then the
  importer's setup, then the texture files the model names
  (beside it, or in its ZIP: `chat/textures.missing`); some missing answers at once, not `isError`, with
  `{status: 'needs_textures', textures, warning, next}` and starts nothing, unless the call has `untextured: true`
  (the user said to go on without them). Otherwise it starts a `mcp_model_import` job (one at a time) and returns its
  `job_id`. `fix_import {project, change, said?, name?}` starts a fix of a finished import. `job_status {job_id}`
  gives status, progress, the project id and the result (with pictures); failed and interrupted jobs are
  `isError`. `job_status` long-polls: it waits up to `wait_seconds` (default 25, at most 50) for a running job
  to end, so a client with no sleep tool just calls it again (the 11-18 user test: a `claude -p` run quit while
  waiting, and the rerun polled in a tight loop). A done job's `result.next` is reworded for MCP
  (`model_jobs.mcp_next`: no card above the reply; a change is `fix_import`).
- The importer's AI asks are the caller's to answer (owner 11-18: "randall should just be for randall in the
  app"). The job hands rigswap a relay folder (`import_job.RELAY_ENV` = `RIGSWAP_ASK_RELAY`, a temp folder that
  goes with the job) and no OpenRouter key; rigswap (`rigswap/ai.py` `_relayed`) writes each ask there as
  `ask-<id>.json`: the instructions it would have sent as the system prompt, the question, the answer schema, and
  the paths of the pictures it would have sent (`sent-*` JPEGs, 1280 px). `job_status` stops waiting as soon as an
  ask is open and answers `status: "needs_answers"` with `asks` (`ask_id`, `round`, `instructions`, `question`,
  `answer_schema`, `pictures`, and `refused_answer` when the last answer did not fit), each ask's pictures
  following as image blocks after a text line naming it (at most `ASK_PICTURES` = 8 per call; later asks wait for
  the next call, counted in `more_asks`). `answer_import {job_id, answers: [{ask_id, answer}]}` first holds a
  skeleton answer to the rules rigswap's skeleton reading holds it to after the schema
  (`model_import/chat/ask_checks.py`, by the ask's `round`: `core fill` / `core fill again` are
  `rigswap/core/fill.py` `entries`, `core fill limb` / `core fill limb again` are its `_limb_fault`). An answer
  that breaks one (an arm named without its hand, a joint not in the ask's table, one side of a pair...) is
  `refused` at once with rigswap's own words ("the left arm names no hand") and is not written: rigswap's schema
  lets a hand be null, takes such an answer, and only says so in a new round ("An earlier answer could not be
  used: ..."; 0.9.0 build 3 smoke). A null neck and anything that needs the model (which side a limb lies on,
  whether the body builds) stay rigswap's, and a value of the wrong kind is left to rigswap's schema check. The
  rules are restated, not imported (rigswap runs in its own Python); `tests/backend/test_relay_answer_checks.py`
  runs the pinned rigswap's own `entries` and `_limb_fault`, from a rigswap clone, on the same answers. Otherwise it
  writes `answer-<id>.json` and waits up to 3 s for rigswap to read it: `accepted`, or `refused` with rigswap's own
  schema check (`problem-<id>.json`; 3 answers per ask) so the client answers again. An ask with no answer for
  10 min (`RELAY_WAIT_S`) takes rigswap's default, and a relayed run may take 90 min (`RELAY_TIMEOUT`) before it is
  stopped. Answers are cached under the model name `client`, apart from OpenRouter's. In-app chat imports still
  ask on the turn's key: rigswap asks its model itself and re-asks it on such a fault, so no app code sees those
  answers.
- **By eye** (`port_tools.py`). An import is a draft; the user's AI looks at it and puts it right part by part, as a
  person porting by hand would. First what it wears: `port_wears {project}` lists the download's files and the model's
  pieces, with the pictures that number them and what the draft left out, and `port_wear {project, on?, off?, file?,
  fitted?, name?}` drafts it again with others (an `mcp_model_import` job, `costume.py --wear <out> <json>`; its asks are
  answered as an import's; steps made before are put by with the old draft). `port_look {project, frames?, views?, show?, on?, tile?, where?}` answers with one picture (the
  original, then the fighter and the import side by side in each pose) and the import's pieces, bones, frames and steps.
  `where` tells what a click on the last picture, a part or a bone is.
  `port_change {project, steps (first?) | undo | replace | try (at?), ...}` changes it and answers the same way; `port_guide` is rigswap's own
  text on how to work and every step there is. A look or a change is one run of the bench: 5 to 10 s, numpy and Pillow
  only, no Blender, no disc image, no AI asked and no key given. The steps are kept in `<project>/rigswap/port/port.json`,
  on the first draft: a later `port_build` starts from that draft and every step, never from an earlier port.
  `port_build {project, name?}` is an `mcp_model_import` job (`costume.py --port <out>`): built with Blender, saved to the
  vault as a new costume. A `fix_import` after a port changes the draft's record, not the port, which still stands.
  The bench draws hair, cloth and tails stiff, and has no lights or culling of the game's: the game is the last check.
- **Cancel.** While an `mcp_model_import` job is queued or running, the window shows a chip in the app header,
  between the wordmark and the tabs (`McpImportChip.jsx`; in the fullscreen skin editor, which hides the app
  header, in that editor's header): "Your AI · Neos as Marth · putting it on the fighter · Cancel" (a `fix_import`:
  "Your AI · changing Neos on Marth · ..."). It reads the job store, fed by the `job` socket event, so nothing
  polls; the job's `extra` carries `model` (the name the costume is saved under, no file extension), `fighter`
  (when known before rigswap picks), `change` (`model_jobs.shown`), `step` and `asking`. `step` is a few plain
  words (`import_job.STEPS`, read from rigswap's own stage lines, never its tools' lines with their clocks and
  paths); `asking` is true while an ask waits in the relay folder, and the chip then says "waiting on your AI's
  answer". The job's `detail` stays rigswap's raw last line, for `job_status`; the chip never shows it. Cancel is
  `POST /api/jobs/<id>/cancel`, as every job's; the chip shows "Stopping…" until the job ends `cancelled`, then
  "Import stopped: nothing saved" for 4 s, and goes. Done and failed jobs just leave it (the vault and the AI say
  how they went). It sits in the header's flow, so it never covers the Dolphin embed or a 3D viewer's controls,
  and takes only the room the wordmark and tabs leave (they never wrap or move): the step shortens first, then
  the model's name, then the fighter; Cancel always shows and the tooltip has the whole sentence.
- `cancel_import {job_id}` is the same stop for the AI (the user said stop; a wrong file or fighter). It waits up to
  15 s for the job to end and answers `stopped` (nothing saved), `stopping` (still ending: follow `job_status`),
  or, for a job that was not running, `already_finished` (with what it saved), `already_failed`,
  `already_stopped` or `already_ended`. Either stop ends rigswap's process tree by PID (`import_job._stop`); the
  import's `cancelled` poll marks the job `extra.stopping`, so the chip shows a stop the AI asked for too. A stop
  that arrives after the vault save leaves the job `done` with the costume, so "stopped" always means nothing
  was saved.
- When a job ends `done` with a costume saved (`result.vault_changed`), App.jsx reads the vault again
  (`useMcpImportSaved`), as Randall's own import does through AssistantPanel's `onRefresh`.
- Any other call slower than 45 s returns `call-...`; `job_status` with it gives the result once done.

### Collection and builds

`randall/mcp/build_tools.py` gives the AI what the window's buttons do for a mod collection and its builds (the
11-18 user tests found these missing). No tool re-implements an app operation: each runs the Flask handler behind
its button in-process (`_route`, the `game_tests._invoke` pattern), so a result is the app's own answer.

- **Which build.** Install, music and export calls take a `project_id` from `list_projects`. The handlers act on
  "the open project", so the call pins that build for its one request (`g.nucleus_project`, which `core.state`
  reads before the open project; `pin_request_project` sets the same for every real request). The window keeps
  its own project and is not told: a page already showing that build shows the change once reopened.
- **Approval** as for the other tools: a call that changes something runs when called. Those calls run one at a
  time (`build_tools._lock`).
- `import_to_vault {path | paths (1-20), slippi?, duplicates?, kind?, title?}`: `POST /api/mex/import/file`
  (`vault/routes/import_unified/routes.py` `import_file`) with the file uploaded the way the window uploads it.
  Pictures picked together go as one upload, anything else one file at a time (`useFileImport.js` `toUnits`). The
  importer's questions get the window's batch answers (`importWithAutoAnswers`): Slippi problems `fix`, what the
  vault has `skip`, a file that could be several kinds the importer's `default` option (its `hints` sent as form
  fields). `slippi: "import_as_is"`, `duplicates: "import_anyway"` and `kind: "<option key>"` choose otherwise; a
  `kind` the importer does not offer is refused with its options and nothing imported. The result names what was
  asked and answered (`answered`), what was added with the ids the install tools take (`added`: `costumes`
  {character, skin_id}, `stage_skins` {stage_code, variant_id}, `custom_characters` and `custom_stages` {slug},
  `extras` {character, extra_type, extra_id}, `patches`, `bundles`, `menu_mods`), `already_in_vault`, `failed` and
  `next`.
- `search_vault_mods {kind, query?, character?}` [RO]: the vault's custom characters and custom stages (slugs) or a
  fighter's extras (each type with its saved `extra_id`s), read from the metadata like `search_vault_stages`.
- `install_stage_skin {project_id, stage_code, variant_id}` [D] (ids from `search_vault_stages`): on the six
  tournament stages, `das_get_status`, then `das_install` when that stage has no Dynamic Alternate Stages yet (new
  builds get it on creation; the result says `dynamic_alternate_stages_set_up_now`), then `das_import_variant`
  with the vault listing's `zipPath` (`das_list_storage_variants`); a Stadium `transformFix` report is passed on.
  Other stages: `stage_slot_install`, which replaces the stage.
- `install_custom_characters {project_id, slugs}` [D]: `install_custom_characters_batch`, then the character
  select re-fit the Install page runs after it: `menu_grid.auto_css_layout`, a port of `cssGridLayout.js`
  `computeAutoCssLayout`, read and saved through `GET`/`POST /api/mex/menus/css/layout`. The result's
  `character_select_grid` gives the screen's `rows` of fighter names, top to bottom and left to right, and
  `added_at` (row, column) for each character just added. A re-fit that fails is reported; the characters stay.
- `install_custom_stages {project_id, slugs}` [D]: `install_custom_stages_batch`, then the stage select re-fit
  (`useCustomStages.js` `autoApplySssGrid`: every page but the first, six wide) through `/api/mex/menus/sss/layout`.
- `install_extra {project_id, character, extra_type, extra_id}` [D]: `POST /api/mex/storage/extras/install`, or
  `/storage/models/install` for a model extra (`useExtras.js`'s rule).
- `inspect_project_stages {project_id}` [RO]: per tournament stage its DAS state and alternates
  (`das_get_stage_variants`, which renames legacy `.usd` alternates to `.dat` as the Stages page does), the other
  stages that are not vanilla with a count per slot state (`stages_slots`), and the custom stages in the build.
- `get_music_playlist` [RO], `set_music_playlist` [D], `add_music_track` `{project_id, playlist, ...}`: the music
  editor's handlers (`projects/routes/music_playlists.py`). `playlist` is `menu` or a tournament stage code (the
  editor has no others). Set takes `[{music_id, chance}]` (chances rescaled to 100; an empty list is vanilla music
  for a stage, refused for the menu). Add uploads one local song (`MUSIC_IMPORT_EXTS`), converted and appended at
  an equal share.
- `export_build {project_id, filename?, csp_compression?, color_smash?}`: `export_job.run_export_job` with
  `background=True` and that build's path and MexManager (the Build button's function, also Randall delivery's).
  Defaults as the Export page: compression from `GET /api/mex/recommended-compression`, name
  `<build>_<YYYY-MM-DD>_<HH-MM>.iso`. It answers with `job_id`, the export's artifact id. `job_status` follows it:
  `server.call_tool` hands an `iso_export` id to `build_tools.job_status` (the same long-poll), which gives
  `percent`, `detail` and, when done, filename, bytes, warnings and `next`; failed is `isError`.
- `save_build_iso {job_id, destination}` [D]: `POST /api/mex/export/save` (`save_iso`, through
  `playable_iso.publish`, so the clean ISO and files Nucleus did not make are refused). `destination` is a folder
  or a path ending in `.iso`.

None of these needs the clean Melee ISO: an export starts from the build. The xdelta patch export
(`/api/mex/xdelta/create`) is the step that diffs against it, and it is not offered.

### Tracker

The user's AI can read the player's own replay data and make Combo Video montages (owner, 12-03: "mcp for combo
video stuff (like so you could make custom transitions or something) and for the ai tracker data analysis thing").
`randall/mcp/tracker_tools.py` only registers; the tools live with their feature, each family behind its gate, read
at call time: the replay data while `nucleome` is on, Combo Video while `combo_video` is on too, the coach's
analyses while `randall` is on. A closed gate's tools are neither listed nor callable ("Unknown tool"), and a build
without the code imports cleanly (`tests/backend/test_app_mcp_tracker.py` blocks the packages in a child). The
families return plain dicts and raise `ValueError` with words for the AI; slow calls go through `calls.run` like the
rest.

**Replay data** (`tracker/mcp/data_tools.py`, read-only). Each tool runs the code its Tracker page uses, with the
same filters everywhere: `character` (the player's), `opponent_character`, `opponent` (part of a connect code or tag),
`stage` (names, nicknames or ids), `since`/`until` (YYYY, YYYY-MM or YYYY-MM-DD). `tracker_stats`, `tracker_games`
and `tracker_deep_stats` also take `source`: `online` (default, games under the player's codes), `offline` (games
without codes where the player marked who they were; `tracker_games` lists the unmarked ones too) or `all`. Offline
needs no connect code.
- `tracker_stats {group_by?}`: the Stats tab's `aggregate.compute_stats`, always the overview plus one breakdown
  (`character`, `matchup`, `stage`, `opponent`, `month`, `session`, `time_of_day`, `quits`), at most `limit` rows
  (says when it cut). `compute_stats` gained the opponent, opponent-character and stage filters for this.
- `tracker_games {result?, limit<=50, offset}`: the Replays tab's `indexer.query_games` (which gained the date
  range), newest first, with the stocks and percent at the end; `total` and `more` page it.
- `tracker_game {game_id}`: one game, its combos (both sides, at most 40) and its deep-stats row when mined.
- `tracker_deep_stats {character, since?, until?, last_n?, opponent_character?, stage?, situations?}`: the deep
  pack (`deep_stats.build_player_pack`): neutral, punish and defence metrics with a glossary, deaths and kills,
  tech, recovery, per matchup and stage. It never starts mining (the Stats tab does); unmined, it says how many
  games are waiting.
- `tracker_combos {role?, ...}`: the Combos tab's `combo_index.query_combos` (which gained `killed` true/false and a
  length range, `min_seconds`/`max_seconds`); `combo_id`s feed Combo Video. `sort: best` is the tab's Best sort; each
  combo then has `score` and `why`, and `note` says so while older ones are not ranked yet.
- `mark_my_games {character?, color?, port?, stage?, date?, since?, until?, game_ids?, unmark?, replace?, dry_run?}`
  (`tracker/mcp/mark_games.py`, registered with Randall's tools so the chat has it too): marks which player the user
  was in many offline games at once, through `indexer.set_me_port`, the Replays rows' own. "Mark all the blue Falco
  games today as me" is `{character: "Falco", color: "blue", date: "today"}`. Every filter given must fit; a game
  where nobody or more than one player fits, or marked as another player (without `replace`), is left alone and
  listed under `left_alone`. Online and CPU games are never touched. Days are this computer's calendar (the
  `tracker_*` filters compare the recorded date). `dry_run` changes nothing; `unmark` clears. The window hears
  `tracker_games_marked` and reloads (`tests/backend/test_offline_stats.py`).
- `tracker_moments {character, kinds, ...}`: filler that is not a combo, for montages (owner, 12-03: "little cute
  like pichu taunting or doing stuff idk to fill space"): runs of the player's action states, kinds `taunt` (the
  common Appeal states plus the character's own, `gamestate.attack_states('taunt', kind)`), `respawn`, `entrance`,
  `idle`, `ledge`, `shield`, `crouch`, and `game_end` (the last 3 s of a won game, from the index alone). The Tracker
  keeps no index of action states, so this is a bounded scan with the Tracker's own parser (`game_trace.load_trace`,
  cached): the player's games newest first, at most `max_games` (40, up to 200) and about 30 s, and the answer says
  how many were read, skipped (with why) and left.

Units, said in every description: replay positions are Slippi frames (60 a second, -123 the first frame, 0 GO);
positions in a finished video are video frames (60 a second from 0) or seconds.

Ranked and unranked are not told apart: the index does not record a game's mode. **No raw SQL tool:** the index
(`nucleome.db`) also holds the cloud vault's Patreon token and the replay paths in the same file, so a query tool
could read them out; these tools never return either. Opponents' tags and codes come from the user's own replays
and are returned as the app shows them. "The player" is the codes the Tracker counts as the user; with none set, the
tools say where to set them.

**The coach's analyses** (`randall/coach/mcp_tools.py`): the Tracker AI already has a query layer, the coach's
tools (`coach_tools_v2.TOOLS`), so it is exposed instead of written again: `tracker_analysis {query, arguments,
help?}` runs one of them with its own schema (unknown or missing parameters are refused with the schema's names;
`help` answers the full description). Read-only ones only: `start_deep_analysis` and `queue_clips` are left out.
Queries over the player's own games take `source` too, but default to `all` (online plus the marked offline games);
`offline_included` in an answer says how much of it was offline. Rivals, sets and rank are online only. No
AI is called. The file is under `randall/coach/`, so the public drop leaves it out with the coach.

**Combo Video** (`tracker/video/combo_video/mcp_tools.py`):
- `combo_video_projects` [RO] (projects, songs, the transition kinds; there are no text overlays),
  `combo_video_project {project_id}` [RO] (every clip with its frames, place in the video, transition, skins, replay
  players and footage state; the bin; where each transition sits).
- `combo_video_edit {project_id? | name, base_version?, ops}`: the editor's buttons as ops applied in order and saved
  once through the editor's own save route (`create_timeline` / `update_timeline` in-process, so the same checks):
  `add` (a `combo_id`, or a `game_id` with frames, `lead_in`/`lead_out`, to the timeline or the bin), `remove`,
  `move`, `duplicate`, `trim`, `transition`, `look` (a clip's skins over the project's), `project_look`, `music`,
  `song` (a `song_id`, or `path`: a local audio file through the request-path gate, copied in by the Upload song
  route), `camera`, `rename`. `add` takes any replay frame range (`game_id`, `start_frame`, `end_frame`, with
  `lead_in`/`lead_out`), or a `combo_id`, and a `camera`. `camera {mode: game|fixed|move, start, end}` is the clip's
  camera from main (`combo_video/camera.py`): a framing is `zoom` 0.3-3, `yaw` -80-80 degrees, `pan_x`/`pan_y`
  -100-100, `lift` -80-80, relative to the game camera; the ranges are in the op schema, and a value outside one is
  refused with it (the editor clamps; an AI is told). Tracked presets `{mode: follow|close|sweep|finisher, freeze,
  port}` film the clip with a free camera planned from the fighters' positions (`combo_video/tracked.py`); `freeze`
  holds the last hit 80 frames (the clip gets 80 frames longer, and `combo_video_project` counts them); `port` picks
  the clip's own player. `{mode: "path", keyframes}` is the editor's Path (`combo_video/camera_path.py`): 1-64
  keyframes `{frame, x, y, distance, yaw, pitch, fov}` at replay frames (the point on the stage it looks at, the
  eye's distance from it, orbit and height in degrees, vertical field of view; omitted numbers default, ranges in
  the schema), joined by a smooth curve that never overshoots (Catmull-Rom tangents, Fritsch-Carlson limited), held
  before the first and after the last; two frames alike are refused. A keyframe's `x` or `y` may be `"me"`,
  `"opponent"` or `"both"` (their midpoint) to follow that fighter, and a keyframe may be a fit, `{frame, fit, fill,
  window?, yaw, pitch, fov}`, that says what to frame instead of `x`, `y` and `distance` (see "Aiming the Path
  camera" below; old paths of six numbers load unchanged). `mode: "default"` (or a `camera` op without a
  mode) leaves the clip on the project's style; `game` is the game's camera whatever the style.
  `{op: "camera_style", style}` sets the project's style (Render for real's Camera style: `game`, the default, or a
  preset). freeze/port with a non-tracked mode, start/end with a preset or a path, or keyframes without a path, are
  refused. A clip reads back as its own camera (`freeze_frames` with a freeze) or
  `{mode: "default", renders_with}`; the project carries `camera_style`. A bad op is refused by index with nothing saved; `base_version` refuses a stale edit. The answer
  warns of a skin a real render could not find. Each save emits `mcp_combo_video_changed`: the open editor reloads
  that project, or asks first when it has unsaved changes.
- Time and impact (owner, 12-04, ticket 112: what the Pichu video did outside the editor), also `combo_video_edit`
  ops: `{op: "speed", clip, speed}` (0.25-2; slow motion repeats frames, a freeze's hold stays 1x; no new
  recording), `{op: "cut_after_hit", clip?, after?, off?}` (ends a clip `after` replay frames, default 34 and
  10-120, after its last hit, read from the replay by `combo_video/hits.py`; without `clip`, every clip that has
  a hit, the others named in `warnings`; `off` drops the option and keeps the end; a `trim` of the end drops it
  too), `{op: "effects", clip?, intensity}` (`off`/`subtle`/`strong`, `default` on a clip; without `clip`, the
  project's default) and `{op: "beat_sync", on}` (every save then plans each clip's `warp` so its impacts land on
  beats: `combo_video/beat_sync.py`). A clip reads back with `speed`, `cut_after_hit`, `effects` (its own, or
  `{mode: "default", renders_with}`) and `beat_sync_warp`; the project with `effects` and `beat_sync`; the song
  with `tempo`, `beats` (a count) and `first_beat_seconds`.
- `combo_video_hits {project_id, clip?}` [RO]: per clip the player and the opponent (port, character, tag), every
  move on the opponent (`frame`, `damage`, `move`: the name of the player's last landed attack on that frame, e.g.
  `fair`, `up-B`; multi-hits one move), `last_hit`, `killed` and `death_frame`, a kill's `kill` (`direction`: the
  blast zone crossed, from the opponent's Dead action: `top`, `left`, `right` or `bottom`; `blast_frame`, its first
  dead frame; `move`), the `impacts` (strength), and where each lands in the video (`video_frame`, `seconds`) at
  the clip's current speed, plus `last_hit_at` and `frames_after_last_hit`. Replays are parsed with the camera's reader (cached); one that
  cannot be read gives that clip an `error` and the others still answer.
- `combo_video_song {song_id, project_id?, from_seconds?, to_seconds?}` [RO]: `tempo`, `seconds`, `beat_count` and
  the beat times (at most 600 an answer, `cut` says how to page; a window must be finite and in order); with `project_id` also `video.beat_frames`, the
  beats on that project's video clock (song time = offset + video time). Beats are found once when a song is
  added (`combo_video/beats.py`, numpy) and kept in its record.
- `combo_video_add_song {path}`: the Upload song route with the file.
- `combo_video_render {project_id, mode, clip?}` -> `job_id`, followed by `job_status` (long-poll up to 50 s;
  `server.call_tool` hands these core.jobs ids to `tracker_tools.job_status`). `real` is `/export/start` (Dolphin,
  every clip with its looks), `clip` is `/clip-renders` (an already rendered clip answers at once, `rendered-<key>`).
  `light` is the editor's Quick export, which only the window can draw (WebCodecs): `mcp_light.py` makes a
  `combo_video_light_export` job, emits `mcp_combo_video_light`, and waits up to 20 s for a window to claim it
  (`POST /api/nucleome/combo-video/mcp-light/<job>` `{state: claim|progress|done|error}`); the window
  (`mcpComboVideo.js` in App.jsx, any page, loading `video/mcpLightExport.js` through a glob) draws the saved project
  with the same real footage the editor would use, runs `/export/mux`, and reports the file (it must be an .mp4 in the
  recordings folder). No window: the job fails saying Nucleus must be open. Cancel (jobs list or `jobs.cancel`)
  answers `stop` to the window's next report, and the drawing stops.
- `combo_video_frames {job_id, frames?, width?}` [RO]: up to 8 JPEG frames of the finished video as MCP images; by
  default the first, middle and last frame of each transition (`transitions.cuts`), else four through the video;
  or `seconds` (video times) or `frames` (video frames), labelled with both.

**Aiming the Path camera** (owner, 12-08, ticket 144: an AI made three real clips and had to write its own solver;
these are what it needed). One module holds the numbers and the maths, `combo_video/framing.py`: the positions, the
projection, the safe area, the fit solver, the followed fighters, the warnings and the schematic. The render's hook
(`assemble.camera_hook`) and the editor's preview (`POST /camera-path`, which now takes the clip's `game_id`) call
`framing.path_table`, which solves fits and reads followed fighters from the replay and then calls
`camera_path.table`, still the only place a path becomes a camera per frame.
- The picture. The real render shows the game's own 642x528 picture (1.216:1), pillarboxed in the 4:3 clip (875x720
  of 960x720) and in the 1280x720 video. Picture units run -1 to 1 across its width and height, x right, y up. The
  camera is a pinhole at the eye looking at `x, y` on the stage's plane (z = 0), no roll; `fov` is vertical and the
  horizontal half-angle's tangent is 1.2173 times the vertical one's (the game camera's aspect; at distance d the
  picture is 2 d tan(fov/2) stage units tall at the point it looks at). The eye: `x + d cos(pitch) sin(yaw)`,
  `y + d sin(pitch)`, `z = d cos(pitch) cos(yaw)`. Positive `yaw` swings the eye right (+x) of what it looks at, so
  the stage's right side is nearer the lens; positive `pitch` raises it, looking down. Worked example (a test):
  `{x: 0, y: 20, distance: 140, yaw: 20, pitch: 10, fov: 34}` puts the eye at (47.2, 44.3, 129.6); (30, 20) lands
  at picture (0.58, -0.04), (-30, 20) at (-0.50, 0.04), the floor's middle at (0, -0.45), Battlefield's ledges
  (+-68.4, 0) at x 1.43 and -1.04 (out of the picture).
- The HUD, measured on real frames (the lite viewer's HUD, `liteHud.js`, has the same layout): the timer at the top
  centre, x -0.27..0.32, y 0.64..0.84; each player's percent display along the bottom in its port's slot, centre x
  (-21 + 14 (port - 1)) / 29.54 (-0.71, -0.24, 0.24, 0.71), 0.25 either side, from y -0.47 down. Safe area:
  x -0.94..0.94, y -0.44..0.62. Stage units: x right, y up, 0, 0 the middle of the main floor's top; a fighter is a
  box from its feet, twice `tracked.HEIGHTS` tall and 1.2 of that wide.
- `combo_video_positions {project_id, clip | game_id, start_frame?, end_frame?, step?, frames?}` [RO]: per fighter
  one list per field over the frames asked (every `step`-th, or `frames`; at most 600 an answer): `x`, `y`,
  `facing`, `alive`, `airborne`, `action` (the common action state's name, `Special<n>` past them), `percent`;
  `port`, `role` (me/opponent: the tracked presets' pick, `tracker.players`), `character`, box `height`/`width`.
  Once: the stage (legal stages: collision lines baked from real games as in the lite viewer, main floor,
  platforms, blast zones, the game camera's bounds from its StageCameraInfo; Fountain of Dreams' side platforms at
  their starting heights; others say they have no geometry).
- Fit keyframes `{frame, fit: me|opponent|both, fill, window?, yaw, pitch, fov}`: `x`, `y` and `distance` are
  solved (an iteration in eye space: centre the boxes' picture box in the safe area, dolly to the fill) so the
  fighters' boxes on `frame`, or over `window` ([first, last], at most 600 frames), span `fill` (0.05-1, default
  0.6) of the safe area's width or height, whichever they reach first. The solve runs on every edit that sets the
  path (stored with the keyframe, so the editor shows it) and again at render; the edit answers it (`solved`:
  the numbers, `reached`, notes when a range held them). `x`, `y` or `distance` with `fit` are refused.
- Followed keyframes: `x` or `y` `"me"`, `"opponent"` or `"both"` follows the fighter's middle (feet + mid-body
  height, held while dead, smoothed 0.3 s like the tracked presets; `both` the midpoint while both fight). Between
  keyframes the fixed parts follow the usual curve and each keyframe's followed part blends in with smoothstep, so
  two keyframes following the same fighter track it exactly, and a fixed keyframe eases into a followed one without
  overshoot. It is read from the replay, so a retrim keeps the camera on every frame both trims share.
- Warnings: every edit that sets or retrims a path clip answers `framing` per clip: `me`, `opponent`, `solved` and
  `warnings` `[{kind, port?, from, to, frames, what}]` (replay frames, longest first, at most 40): `outside` (less
  than half of a fighter's box in the picture), `under_percent` / `under_timer` (its middle under one), `small`
  (shorter than 6% of the picture's height), `below_floor` (the eye under the main floor over the stage),
  `past_backdrop` (the point looked at past the game camera's bounds by 30 units, a yaw past 25 degrees, or the
  eye past a blast zone: an estimate; the trial saw Yoshi's Story's backdrop end at about 22). Dead or respawning
  fighters are never warned about. Warnings never refuse an edit.
- `combo_video_preview {project_id, clip, camera?, frames? | count?, width?}` [RO]: a PNG strip (one MCP image) of
  up to 8 frames: the picture's shape, the stage's lines, blast zones (red) and the game camera's bounds (olive)
  projected through the clip's path (or `camera`, a path not yet set), each fighter's box in its port's colour with
  a nose on the side it faces, the HUD shaded and the safe area dashed; plus each frame's eye, look-at point and
  fighter boxes in picture units, the solved fits and the warnings. A wireframe of the same projection: no models.
- The projection was checked on the trial's real Dolphin render of a Path clip on Battlefield (t114-render, 240
  frames, yaw -50..45, pitch -10..55, fov 24..50): Battlefield's floor and platform lines, projected through the
  clip's own camera table, land on the platforms in all seven frames looked at (app/scratch/t144/projection/
  overlay.py, not kept in git), and front on at frame 630 the main stage's ledges land at 133.5 and 826.5 px of the
  960x720 clip against the model's visible edges at 126 and 833 (its rim is about 1.4 units wider than the collision
  line; `test_the_projection_lands_on_the_real_render` keeps those numbers). The trial's own fit, an aspect of 1.195
  on those two edges, was that rim.
- The cut (found by the trial: clips landed 2 to 6 frames late). The dump's slots run on a 60 a second clock (its
  AVI rate is 60/1) while the game makes about 60.05 frames a second of emulated time; when two frames fall in one
  slot Dolphin drops one, so the slot of a frame drifts about one per 1,100 frames. Read on the in-game timer of four
  real renders: slot - frame was 122 at frames 600-720, 121 at 780-839, 118/119 at 4689-5089, 115/116 at 7143,
  114/115 at 7283-7832. `assemble.dump_slot` models it (within a frame of all those, missing one by a frame); the
  old constant 121 cut late clips up to 7 frames late. Cached clips re-record (clip_cache.RENDER_VERSION 6). The
  camera hooks were never affected: they count game frames.
- Timing for music sync: `combo_video_project` and every edit answer each clip's `starts_at_frame`/`ends_at_frame`
  (video frames, inclusive) and `starts_at_seconds`/`ends_at_seconds`, `total_frames` and `seconds`, the song's
  length (ffmpeg reads it once) and offset (song time = offset + video time), and each transition's cut and blend
  window in frames and seconds. Transitions never shift those times (held frames, below).

**Transitions** (`transitions.py`). A clip's `transition` is the one into it. `cut` and `fade` (dip through black)
are the editor's; the rest are ffmpeg `xfade` transitions: `fadewhite`, `crossfade`, `wipeleft/right/up/down`,
`slideleft/right/up/down`, `circleopen`, `circleclose`, `pixelize`, and `custom` with `transition_expr`.
`transition_frames` (2-120, default 24) is the whole length, capped at half of either neighbour. No transition moves a
frame or changes the length: for a blend each clip is held on its edge frame (`tpad` clone) for the other half, so the
blend covers the last h frames of one clip and the first h of the next, and the song stays in sync. The final render's
`_assemble` and the light export's mux (`mux_graph`, from the `clips` field the window now sends) draw the same graph;
with no blend the final render's graph is exactly the old one and the mux still copies the video. The editor's preview
draws only cut and fade; the inspector says so and offers every built-in (choosing one drops a custom expression).

A custom transition is an xfade custom expression, never a filtergraph: `check_expr` drops spaces (ffmpeg's evaluator
does too, so what is checked is what it reads), then allows only letters, digits and `. + - * / ^ ( ) ,` (no quote,
backslash, colon, semicolon, bracket or `=`, so it cannot leave its quoted option or add a filter, file, device or
protocol), at most 400 characters and 24 brackets deep, and only these names: `X Y W H P PLANE A B PI E PHI` and the
pure functions (`a0..a3`, `b0..b3`, trigonometry, `if`, `lerp`, `clip`, comparisons, ...). Refused: `while`, `root`,
`taylor` (loops that could hang a render), `st`, `ld`, `print`, `random`. `combo_video_edit` also runs a new
expression once through ffmpeg on two tiny frames, so an argument mistake shows at once. The blend runs in `gbrp`
(PLANE 0 green, 1 blue, 2 red; every plane full size) and P goes from 1 (the clip before) to 0 (the next). What it
cannot do: read anything but the two frames at the cut (no other clip, file, text, picture or audio), keep state
between pixels, or last longer than 120 frames.

### AI usage (who pays)

The AI-backed tools (`credits.AI_TOOLS`: `generate_material`, the one call the chat hands its turn's key,
`assistant/engine.py` `image_key`, that a client AI cannot do itself: it makes images) spend the same Randall
usage as the in-app chat: the signed-in person's Patreon-provisioned key and allowance. The model import is not
one of them: its asks are answered by the client AI (Jobs above), so it needs no sign-in and spends nothing.

- The window holds the Patreon app token. `App.jsx` (`randall/assistant/mcpAccount.js`) sends it to
  `POST /api/mcp/account {"token": ...}` at launch and on every entitlement change: a link sends the new token, a
  sign-out (including the automatic one on `invalid_token`) sends `null`. The backend keeps it in memory only
  (never on disk, in a log or in an answer); quitting ends it. The route needs the window-only key
  `X-Nucleus-UI-Key` (`core/ui_channel.py`): the AI client holds the backend token too, and could otherwise
  sign the backend out or hand it someone else's token.
- Before each AI call the backend asks the website's `ai-entitlement` function with that token, as the chat does
  before each turn, and applies `access.js` `assistantAccess` rule for rule: active with usage left and a key ->
  that key, for this call only; used up (with the free refill or monthly reset date), paused, not a member, not
  ready, or the check failed -> `isError` with the app's own words and nothing sent. An `invalid_token` answer
  forgets the token.
- Nobody signed in: the machine's own OpenRouter key (`OPENROUTER_API_KEY`, else `~/.nucleus-secrets/openrouter.key`)
  is the developer fallback. A signed-in person's verdict is final: used-up usage is never sent on that key.
- Neither: `isError` "The AI parts of Nucleus need you signed in: open SSBM Nucleus and connect Patreon in Settings
  ... Searching, the vault, builds and the labs still work without it."
- A chat turn's own caps (images per turn) have no MCP equivalent: there are no turns. Each call is bounded by its
  arguments (`generate_material` takes at most 4 prompts), and the provider key's own limit still applies.

### Problem reports

`report_problem {title, markdown, job_id?, import_id?, chat_id?, model?, effort?}` lets the user's AI write a
problem report for the developer. **Nothing is sent by the call.** It names what the report is about by id only: an
`mcp_model_import` job (`job_id`), a model import's folder under the imports root (`import_id`, a result's
`project`; a job's own project is found from the job) and a Randall chat (`chat_id`). Any other argument, a path in
an id (a slash, a backslash, a drive letter, `~`, `..`) and a model name or effort shaped like a path are refused
before anything is read; a network path is refused by `call_tool` as for every tool. An id that names nothing is
refused too, and nothing is made.

Nucleus assembles the package itself (`randall/reports/problem_report.py`) in
`<storage>/assistant/problem_reports/<id>/`:

- always: `report.md` (the markdown, at most 200 KB, refused over that) and `metadata.json` (title, the ids, the AI's
  model and effort as it gave them, versions: Nucleus, Python, the OS and the model import tools' state, the job's
  timings, and the error output: the job's error, the importer's failure fields and the last 40 lines of its log);
- optional, each a checkbox in the window: the import's records (the job record, `workflow/job.json`,
  `rigswap/result.json`, `randall.jsonl`, the newest part of `workflow/job.log`), the newest part of Nucleus's own
  log (`mex_api_<date>.log`), the chat's transcript (as "Report this chat" renders it, without costs), the import's
  preview pictures (at most 8) and the source model file (the job's `source` or the import's `download`; not ticked
  at first; a disc image, a non-model file or a file of the user's game, `chat_report_files.excluded_reason`, is
  never collected).

Every text part is scrubbed with the chat report's scrubber (home-folder user names, tokens, OpenRouter keys,
credential-looking environment values) before it is written, and every part is copied in and hashed when the report
is made, so what the window shows is what goes. Caps: one attachment 24 MB, all of them 40 MB (the worker takes
64 MB); a part past either is listed by name and size and never copied or sent. At most 3 reports wait at once and
6 are made per hour; one nobody sends within 3 days expires, and an ended one is forgotten a day later.

The call answers `{report_id, status: "waiting_for_user", sent: false, note, attachments: [{name, label, kind,
bytes, optional, include, too_large}]}`; the note starts "Waiting for you to confirm in Nucleus". The window hears
`mcp_problem_report` on Socket.IO (and reads the list when it connects) and shows the oldest waiting report
(`McpProblemReports.jsx`): the title, which AI wrote it, the markdown, every attachment with its size and a checkbox
for each optional one, the chat report's consent line, and Send and Discard. Send posts the ticked names to `POST
/api/mcp/window/problem-reports/<id>/review`, which freezes them into one ZIP with a `report.json` summary (what is
in it, what was left out and why) through `chat_report.freeze` (an approval hash over the worker meta and the
manifest, as "Report this chat" does), then posts `{submission_id, approval_hash, consent: true}` to `POST
/api/mex/chat-reports/submit`: the same submit, worker, transport, lease and retry rules. The worker files it as a
chat report (`kind: "chat"`, `chat.surface: "mcp"`, which it shows as unknown; the worker is not changed) with the
description `AI problem report: <title>` and the AI's model. Discard deletes the copies and sends nothing. The
three window routes and the submit route need the window-only key, so the AI client, holding only the backend
token, can neither read the waiting reports nor send or discard one.

`problem_report_status {report_id, wait_seconds?}` [RO] answers `waiting_for_user`, `sent` (with the first 8
characters of the worker's id as `reference`), `discarded` or `expired`; with `wait_seconds` (at most 50) it waits
for the person to decide.

### Images

Images are base64 MCP image blocks after the text block: `vision.tool_images` for the lab tools and import
results, the portrait of `preview_portrait`, and the skin cards of `present_vault_skins`. Paths under `/storage`
and assistant preview URLs are read from the vault; nothing outside it is read.

## Creation toolkit gateway

`native_port` (fighters from other games) and `stage_workbench` (custom stages) live in the developer tools
(`tools/fighterport`, `tools/stages`), which the app does not ship. The app always lists both, with the harness's
own descriptions and input schemas copied as static JSON (`toolkit_schemas.py`; the drift test
`tests/tools/test_app_mcp_toolkit_schemas.py` compares it with `harness_mcp.TOOL_DEFS`), each description
prefixed "Needs the Nucleus creation toolkit (a source checkout); the app asks for it if it is not set up."
Settings > AI > Creation toolkit (`app/frontend/src/settings/CreationToolkitSection.jsx`) says so to the user and
opens the public repo's `tools/creation/SETUP.md` (its `CREATION_TOOLKIT_GUIDE` follows `REPO_URL`, branch main).

- **Not set up:** a call returns `isError` with the steps: clone `REPO_URL` (`toolkit.py`, the one place it is
  written), run `tools/creation/setup.ps1`, call `connect_creation_toolkit`, and "If you have a shell (for example
  Claude Code), first ask the user "Can I clone the Nucleus creation toolkit and set it up?"". Also: the .NET SDK
  for `stage_workbench`, and that the source games are the user's own.
- **`connect_creation_toolkit {path}`** checks `<path>/tools/harness/harness_mcp.py` and a Python at
  `app/venv` or `.venv` without running anything, then asks the person in the app window (`window.confirm`,
  "Connect a creation toolkit?" naming the folder and the Python it will run, and that it is told where the
  vanilla disc is; the AI client's own prompt is not
  enough, since a prompt-injected AI can talk its user past it). Only after Allow does it run that Python once
  (the package probe), save the folder in `<vault>/assistant/mcp.json` and report what it found (python, harness,
  dotnet). Deny, no answer within 5 minutes (`CONFIRM_SECONDS`; the call becomes a `call-` job after 45 s), a bad
  folder or a network folder are `isError` and save and run nothing.
- **`creation_toolkit_status`** [RO]: the saved folder and the same report, from looking at the folder only: it
  never runs the saved Python (`probe=False`).
- **Forwarding:** the first call starts `<toolkit python> -u tools/harness/harness_mcp.py` in the toolkit folder
  (stdio, no window, stderr to `<logs>/creation_toolkit.log`, owned by the backend so it ends with it, without the
  app's `NUCLEUS_*`, PyInstaller and `PYTHONPATH` variables), initializes it once, keeps it, and restarts it if it
  died or the folder changed. `native_port` and `stage_workbench` are forwarded as themselves; their result
  comes back as the child returned it. Both are job-shaped there (start, then `op: status`). Before it starts
  the child, `share_vanilla_disc` writes the app's vanilla Melee disc to the checkout's own
  `app/storage/vanilla_iso.json` when that file is not there: a port builds its project from that disc, and a
  checkout nobody runs the app from never records one, so every port stopped at preflight (Discord #147). The
  window's question says so.
- **The rest of the harness:** `toolkit_tools {names?}` [RO] lists the harness tools in `toolkit.PASSTHROUGH`
  (summaries, or full descriptions and schemas for `names`, read from the child's own `tools/list`, so a newer
  checkout describes itself) and `toolkit_call {tool, arguments}` runs one. Harness results name their
  pictures as file paths; `toolkit.with_pictures` attaches the first four (scaled to 960 px wide) as images, for
  a client that cannot open files. Offered: the solo in-game session
  (`harness_info`, `dolphin_status`, `boot_match`, `do_move`, `step`, `send_input`, `debug_draw`, `game_state`,
  `screenshot`, `set_player`, `freeze`, `end_session`), `frameshot`, `stage_shot`, `run_ingame_test`, `fps_batch`,
  `netplay_desync` (two Slippi accounts; `op: check` first), `extras_doctor`, `mexcli`, `fsm_patch`, `iso_file`,
  `dat_probe`, `detect_content`, `decomp`, `render_csp`, `render_stock`. Not offered: the dev backend (`api`,
  `backend_*`, `vault_*`, `retake_csp`, `build_modded_iso`: the app's own tools do these), raw RAM pokes
  (`read_ram`, `write_ram`, `ram_search`, `poke_dat`, `effect_probe`), maintenance (`csp_regression`, `mex_codes`,
  `wait_for_file`), `hsdraw` and `rigswap`. A test (`test_every_passthrough_tool_is_in_this_checkouts_harness`)
  keeps the list in step with the harness.
- **Package check:** connect and status run the toolkit Python once and report `missing_packages` from
  `tools/creation/requirements.txt` with a note (it still connects: ports may run in another Python named in
  `app/scratch/creation/settings.json`).
- **Setup:** `tools/creation/setup.ps1` (`-WhatIf` shows the steps) makes `app\venv`, installs
  `app/requirements.txt` and `tools/creation/requirements.txt` (UnityPy, fmod_toolkit, ssbh_data_py, scipy,
  shapely, pyfqmr, PyYAML, opencv-python-headless; not torch, modal or huggingface tooling), runs
  `tools/build/fetch_native.py all`, and checks for the .NET SDK. User steps: `tools/creation/SETUP.md`.

## Not included

- The chat itself: no chat turns, task cards, journal or turn-end autosave. A Skin/Stage Lab result is saved
  only when the AI saves it (the descriptions say how).
- The window's context: the website account sign-in (`set_website_mod_like`),
  and the play card of `test_in_game` (use `action=status`).
- The rest of the developer harness (in-game harness, hsdraw CLI, ISO builds through a headless backend, rigswap
  ops). The toolkit's results stay in its work folders; importing a built fighter or stage ZIP into the installed
  app's vault is done in the app. The toolkit runs on its own checkout's data, not the app's vault.
- Concurrency: Randall tool calls run one at a time (one lock), like chat replies. A call can still run beside a
  reply in the app's own chat.
- Of the build buttons: taking things out of a build (alternates, custom characters and stages, an extra or a
  replaced stage back to vanilla), DAS button assignment and the Stadium transformation freeze, menu mods (CSS,
  SSS, pause, HUD) into a build, the CSS/SSS layout editors (only the automatic re-fit runs), the xdelta and
  texture-pack exports, and custom characters' own costume lists. Patches and bundles are imported but make a
  whole game from the clean ISO in the vault; they are not put into a build.
- Of Combo Video: deleting projects, songs or clip renders, and starting the Tracker's own scans and deep-stats
  mining (the window's buttons do those). The editor has no titles or text overlays, so neither do the tools.
- Resources, prompts, SSE streams and progress notifications.

## Tests

- `tests/backend/test_app_mcp.py`: token 401, initialize, notifications, bad messages, assistant off, the app
  registers the route, tools/list (valid inputSchemas, annotations), `search_vault` on the test vault, unknown
  tool and bad arguments, images, an approval tool with its undo, choice refusal, `attach_file`, network paths
  refused for every tool before anything is opened, the toolkit status running nothing, connect waiting for the
  window (declined, unanswered, allowed) and the window-only question routes, a slow call as a
  job, `import_model` refusals and a stubbed import job, the ask relay (a stand-in rigswap asking two questions:
  `needs_answers` with the picture, a refused answer handed back, accepted, a stale ask id), a skeleton answer
  with a handless arm refused at once and never written, `cancel_import` (stopped with nothing saved, the chip's
  fields and `stopping` on the record, already stopped, a stop after the save left done), the documented tool
  count, the toolkit unconfigured / bad folder / forwarding to a
  fake harness (with restart), and (slow) a real `stage_workbench {"op":"guide"}` through this checkout.
- `tests/backend/test_relay_answer_checks.py`: `ask_checks` on its own, and against the pinned rigswap's
  `entries` and `_limb_fault` (skipped without a rigswap clone).
- `app/frontend/src/randall/assistant/mcpImport.test.js` (the chip's states on the real job store, Cancel through
  the cancel route, a failed Cancel, the stopped note going, the vault refetch on a saved import only) and
  `McpImportChip.test.js` (the chip as drawn, no inline styles). `tests/backend/test_assistant_import_job.py`
  covers `import_job.next_step`, the step words the chip shows.
- `tests/backend/test_app_mcp_build_tools.py`: the build tools' listing and annotations; `import_to_vault`
  answering the importer's questions (scripted engine) and once through the real importer; the real DAS and
  replace-slot installs on a temp build while the window has another open; custom characters and stages with
  their re-fits, extras routing and music through recording handlers; an export job followed by `job_status` and
  saved for real; `menu_grid` against the window's constants, and (slow) against `cssGridLayout.js` run by node.
- `tests/backend/test_app_mcp_tracker.py`: the families' listing and annotations, a closed gate and left-out code
  listing and running none of their tools (and, slow, the server in a child that cannot import Combo Video or the
  coach), every replay-data tool on a seeded index with filters, caps and refusals, a Combo Video timeline built,
  reordered, trimmed, dressed and refused through the tools and read back by the editor's route, songs, a light
  export drawn by a stand-in window (claim, progress, done, no window, cancel, error), real and clip renders through
  the editor's routes, frames around each transition and at given times (slow, ffmpeg), `tracker_analysis`
  (`@needs('randall')`), combos by kill and length, moments (taunt, respawn, game end) read from a synthetic replay
  with a missing one reported, a timeline with cameras, a song from a path and its timing in frames and seconds,
  and speed, cut after the last hit (one clip and every clip), effects, a song's beats and beat sync through the
  ops, `combo_video_hits` and `combo_video_song`; aiming a path on a synthetic replay: positions with the stage,
  a fit and a followed keyframe set with the framing answered, the preview's picture, refusals, and the hits'
  move names and kill.
- `tests/backend/test_combo_video_framing.py`: the projection against the real render's numbers and the worked
  example, fits reaching their fill (four angles) and over a window, a fighter leaving the picture warned for
  exactly its frames, the HUD, small, floor and backdrop warnings, followed keyframes tracking a moved fighter and
  surviving a retrim, keyframes stored clean, the schematic, the dump's slot drift, and move names and kill
  direction.
- `tests/backend/test_combo_video_speed_effects.py`: the timing model (speed, the freeze's 1x hold, warps), hits,
  kills and impacts on synthetic positions, the effect and speed filters (and, slow, a real ffmpeg showing exactly
  the frames the editor maps), a click track's beats, the sync, and the routes and save.
- `tests/backend/test_combo_video_transitions.py`: the allow-list (good expressions, and each kind of bad one), the
  timeline's fields, the old graph unchanged without blends, held frames and offsets, the light mux and its route,
  and (slow) a real ffmpeg keeping every frame and drawing the wipe and the custom wipe where expected.
- `app/frontend/src/tracker/video/mcpLightExport.test.js`: the window's light export (claim, draw with real
  footage, mux with the clips, taken, stopped, failed) and the transition helpers.
- `tests/tools/test_app_mcp_toolkit_schemas.py`: the static schemas match the harness.
- `tests/electron/mcp-relay.test.js`: forwarding, notifications, parse errors, starting the app and waiting, giving
  up, 401 and refused-connection recovery, 404, and the discovery file.
- `app/frontend/src/settings/mcpCommands.test.js`: the commands the card shows.
- `tests/backend/test_mcp_problem_reports.py`: the call assembles a scrubbed report and sends nothing (the network
  recorded); a token-only caller can neither list, freeze, discard nor submit; paths, unknown arguments and ids
  that name nothing are refused and make nothing; the markdown and title caps, the waiting and per-hour limits, and
  attachments over the per-file and total caps listed and never sent; Send through the real chat report submit
  with `requests` mocked (the worker meta, the ZIP's members, the ticked source model, nothing of the home folder);
  Discard; `problem_report_status` waiting for the decision and an old report expiring; a chat by its id.
  `app/frontend/src/randall/assistant/problemReport.test.js`: the review as drawn and the send flow.
- `app/frontend/src/randall/assistant/mcpAccount.test.js`: the window's question watcher (each question once, a
  failed dialog is a no); `app/frontend/src/shared/transport/api.test.js`: only the question routes get the key.
- AI usage: in `test_app_mcp.py`, no sign-in gives the sign-in message and sends nothing, the window's token bills
  the call (provider mocked) and sign-out clears it, each call rechecks the entitlement (used up, paused, not a
  member, offline, invalid token), the machine-key fallback, and the account route's guard and checks;
  `app/frontend/src/randall/assistant/mcpAccount.test.js` for the window's side.
