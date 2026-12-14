# The Nucleus Unlocked client feed

Play installs and updates Nucleus Unlocked, the game client (the Source Port client the client repository's
`windows-build/client_release.py` packs, `docs/client-release.md` there) from one signed file per platform:

    https://releases.ssbmnucleus.net/client/windows/latest.json     Windows
    https://releases.ssbmnucleus.net/client/linux/latest.json       Linux, since app 0.10.1
    https://releases.ssbmnucleus.net/client/mac/latest.json         Apple silicon, macOS 15 or later

The Windows example defines the common format. See [Linux](#linux) and [macOS](#macos) for platform details.

Code in `app/backend/play/platforms.py` defines per-platform names and paths.
`app/backend/play/client_feed.py` (the feed, the checks, the unpacker),
`app/backend/play/managed.py` (install, update, the switch), `app/backend/play/ed25519.py`
(the signature check, pure Python), the Play page's cards (`app/frontend/src/play/`), and the
publisher's side `tools/build/client_feed.py` plus `tools/build/release_to_r2.py --client-zip`.

## Trust

The same scheme and [bundled public keys](UPDATE_KEY_ROTATION.md) as the app's own update feed.

* Ed25519 signatures must verify with `app/electron/updates/update-public-key.pem` or the optional
  `update-public-key-next.pem` in the same directory. Both files are bundled with the backend when present.
* The signature covers the canonical JSON of the feed without its `signature`: keys sorted, no
  spaces, UTF-8 (`release_to_r2.canonical_manifest_bytes`), and is
  `{"algorithm": "ed25519", "value": "<base64 of 64 bytes>"}`.
* Every address in the feed, and every redirect, must be HTTPS on `releases.ssbmnucleus.net` under
  the platform's own folder (`/client/windows/`, `/client/linux/` or `/client/mac/`). The ZIP and
  the file list are pinned by exact length and SHA-256.

A development backend (never a packaged one) can be pointed at a local stand-in for testing:
`NUCLEUS_CLIENT_FEED_URL=http://127.0.0.1:<port>/...` together with
`NUCLEUS_CLIENT_FEED_PUBLIC_KEY=<a PEM file>`. Only then is that key accepted, and only for URLs on that
same address and port. A frozen build reads neither variable. To skip the feed entirely, a development
backend can start every game from a client folder you built (`tools\dev\client-folder.txt`, see
DEVELOPMENT.md "Try an unreleased Nucleus Unlocked build").

## The feed (format 1)

```json
{
  "schema": "nucleus-client-feed",
  "format": 1,
  "version": "0.1.0",
  "minAppVersion": "0.10.0",
  "commit": "81447d35...",
  "notes": "Nucleus Unlocked 0.1.0",
  "pub_date": "2026-11-25T08:00:00Z",
  "platforms": {
    "windows-x86_64": {
      "url": "https://releases.ssbmnucleus.net/client/windows/NucleusClient-0.1.0-win64.zip",
      "size": 123456789,
      "sha256": "<64 hex>",
      "manifest": {
        "url": "https://releases.ssbmnucleus.net/client/windows/NucleusClient-0.1.0-win64.manifest.json",
        "size": 45678,
        "sha256": "<64 hex>"
      }
    }
  },
  "signature": {"algorithm": "ed25519", "value": "<base64>"}
}
```

| Field | Meaning |
|---|---|
| `version` | the client's version, plain `X.Y.Z`; its `melee_source.exe --print-info` must say the same |
| `minAppVersion` | the oldest SSBM Nucleus that may install it (a prerelease tag on the app is ignored) |
| `commit`, `notes`, `pub_date` | shown only |
| `platforms.windows-x86_64.url/size/sha256` | the client ZIP, `NucleusClient-<version>-win64.zip` |
| `…manifest.url/size/sha256` | the packager's sidecar, `NucleusClient-<version>-win64.manifest.json`, unchanged |

The sidecar (written by `client_release.py`): format 1, kind `nucleus-client` (exactly; the older
`melee-unlocked-source-port-client` is refused), `name` `NucleusClient-<version>-win64` (the ZIP's one top
folder and the stem of both file names), `version`, the build facts (`git_commit`, `toolchains`,
`plugin_format`, `plugin_abi`, `notes`, and `print_info`, the packaged program's own `--print-info`
answer), `files` (every file's `path`, `size`, `sha256`, sorted, without `release-manifest.json`) and
`zip` (`name` = `<name>.zip`, `size`, `sha256`). The ZIP holds `<name>/<path>` for every listed file
plus `<name>/release-manifest.json`, the sidecar without `zip`, which must be there and match.
Nothing else is accepted: an entry outside the folder, an unlisted or missing file, a size or hash that
differs, a link, an encrypted entry or a Windows-unsafe name fails the install.

The installed client must also be a release build: after unpacking, its `melee_source.exe --print-info`
must say `"public_build": true` and `"game_public_build": true` (the client's `NUCLEUS_PUBLIC_BUILD`;
`client_release.py` packages release builds). Play requires those facts both at installation and
before starting a game.

## Where it installs

Beside Play's own data, never inside it (the game refuses a client inside the folder it keeps saves in):

    <data>/nucleus-client/
      state.json                  the active version, one waiting for the game to close, the last failure
      versions/<version>-<8 hex>/ one verified client each
      staging/, downloads/        an install in progress (removed on failure, Cancel or crash)

On Linux and macOS, the managed root, its install directories, and extracted directories use
mode 0700. An install also tightens the permissions of existing managed directories.

`<data>` is `%LOCALAPPDATA%\SSBM Nucleus` in a packaged build (`app/` in a source checkout). An install
never writes Play's saves, its `port-settings.ini` or the player's disc. The new version is switched to
only after every file matched and its `--print-info` answered with the feed's version; while a game runs
it waits and is switched to when the game closes. After saving the switch, the updater moves each
top-level entry in the old version's `TexturePacks/` with a single same-volume rename. Existing
destination names take precedence, ignoring case on Windows and macOS. Links, junctions, mount
points, and failed moves stay in the old version. Cleanup keeps any version that still has entries
in `TexturePacks/`. At startup with the game closed, the same move can recover missing packs from
older versions still on disk. Move errors are logged and the verified version remains active.

Pack switches stay in `port-settings.ini`. This migration covers `TexturePacks/` only. Custom music,
borders, menu backgrounds, shaders, Dolphin-layout textures, and texture dumps remain outside its scope.

All launches with Nucleus Unlocked use the installed client. Updates compare version numbers.
A managed 1.x test client is considered newer than
0.1.0, so use a fresh profile to verify the first public install.

## Before starting a game

By default, Play passes `--fighters-dir none` for every game and leaves saved fighters in place.
Project export reports one count under **Left out** and skips fighter plugins, rosters and name calls.
With `NUCLEUS_UNLOCKED_FIGHTERS=1`, the built-in Nucleus Unlocked launch passes `--fighters-dir <data>/play/Fighters`, beside
`NewStages` and `MenuMods`. Play moves individual files and folders from `play/data/retail/fighters`
when their names are free. Conflicts and failed moves stay in place and are logged.
Added games use only a roster supplied by their project, otherwise `none`. Vanilla and the
replay viewer always get `none`.

Opening Unlocked checks the feed if it has not been checked in the last 30 minutes or the previous
check reached its deadline. A game or replay
started with the managed client checks again with a three-second deadline and compares the verified
offer against the active client's version. The page, launcher and installer share a feed request
already in progress until that request reaches its own eight-second deadline. A check arriving after
that deadline starts a fresh request. While the launcher waits, the Games card or the Tracker replay
button is disabled and shows **Checking for updates…**. A second start is refused immediately.

A verified newer release changes the Play button to **Update**. The card keeps that offer even if
a page check fails later. If the app is too old for the release, the card tells the player to update
SSBM Nucleus first. An unreachable, slow or unverifiable feed allows the launch and logs the check
failure. **Check and play** in the card's menu runs the launch check again when the card shows **Update**.

Each read has one wall-clock deadline across connecting, redirects, headers and the body. The file
list has 30 seconds and the ZIP has one hour, with shorter idle limits still in effect. Expiry closes
the connection. **Cancel** also closes the installer's connection. If a launch or page check is still
waiting on the same feed request, it can finish within the original deadline. A failed or canceled
update leaves the installed version in place. The card shows the reason when it is the latest message
and offers **Play** for a fresh check. If that check still verifies a newer version, the card returns
to **Update** and keeps the reason visible.

Both Windows and Linux use their respective signed feed through the same verifier. Dolphin and
the standalone game settings window open without a required update check.

## Portraits at launch

The game client ships no Nintendo-derived portraits. Before every client start (shelf games,
replay viewing and the settings window), `play.launch.start` calls `_sync_sheik_portraits` with
the parent of `--settings-path`, including the per-game profile for an exported project. It copies `Sheik/PlSk<color>/csp.png` from
`core.config.VANILLA_ASSETS_DIR` to `<play_root>/Portraits/PlSk<color>.png` for exactly
`Nr`, `Re`, `Wh`, `Gr` and `Bu`. For each color missing from that setup-populated folder, it
falls back to `core.config.RESOURCES_DIR / 'utility' / 'assets' / 'vanilla'` with the same
relative path, the bundled originals first-run setup copies. Portraits therefore also work
before setup has run. A missing primary source only warns if the bundled source is also missing.
Only missing or byte-different files are copied, through a temporary file in `Portraits` followed
by an atomic replace. Missing sources or failed copies produce one warning per launch and do not
prevent it. This shared start path has no platform branch and never writes portraits into the
client install or a macOS app bundle.

## Linux

Since app 0.10.1 Play installs, updates and starts Nucleus Unlocked on Linux as it does on Windows.

**One feed per platform.** Linux reads `client/linux/latest.json`, the same format 1 feed with the one
platform key `linux-x86_64`, signed with the same key, every address under `/client/linux/`. It is a
second file and not a second `platforms` key in the Windows feed, for three reasons:

* A shipped Windows 0.10.0 app is untouched: it reads `client/windows/latest.json`, looks only at
  `platforms.windows-x86_64` and accepts only addresses under `/client/windows/`. Publishing a Linux
  client never rewrites or re-signs that file, so nothing a Windows app reads changes by one byte.
* A feed has one `version` and one `minAppVersion`. Two files let the Linux client ship later than, or
  be withdrawn without, the Windows one (the first Linux client needs app 0.10.1, the Windows one 0.10.0).
* A Linux download address inside the Windows feed would have to sit under `/client/windows/` to pass a
  0.10.0 app's own check of the file, or the trusted prefix would have to widen to `/client/`.

A feed signed for one platform is refused by the other: its platform key is missing ("it has no Linux
client") and its addresses are under the other folder.

**The package is a ZIP with a sidecar too**, `NucleusClient-<version>-linux-x86_64.zip` and
`.manifest.json`, laid out like the Windows one, so one unpacker and one set of rules serve both
(`client_feed.extract`): one top folder, every file listed with its size and SHA-256, nothing extra,
nothing missing, no links, no special files, `release-manifest.json` inside matching the sidecar. The
client's `tools/package_linux_release.py` writes them beside the `.tar.gz` people download by hand,
which Play does not read. The Linux sidecar uses these platform-specific fields:

| Field | Meaning |
|---|---|
| `platform` | `linux-x86_64`, required. A Windows sidecar has none (or `windows-x86_64`); either app refuses the other's |
| `files[].executable` | `true` on the programs: `melee_source` (required), `Nucleus.sh`, the shader tools in `bin/`, `tools/7zr`, `tools/xdelta3`, the libraries in `lib/` |
| `min_glibc` | Optional Linux glibc floor as a `major.minor` string |

The signed `platforms.linux-x86_64` feed entry can also declare `minGlibc` as a `major.minor` string.
Play uses the higher floor if both fields appear and defaults to 2.38 if neither appears. It requires
x86-64 and checks the floor against the running system before requesting the client ZIP.

On install a marked file gets mode 0755 and every other file 0644. A marked file must begin as an ELF
program or a `#!` script, or nothing is installed. The ZIP's own mode bits are never read. The package
must list `melee_source` and `melee_game.so`; the Windows names are refused.

**A release build.** The Linux program's `--print-info` says `"public_build": true` but
`"game_public_build": null`: reading its own library is Windows-only code in the client. Play therefore
reads `melee_game.so` itself (`client.library_exports`: the ELF dynamic symbol table, nothing is run)
and requires the exported `mu_public_build`, which only a `NUCLEUS_PUBLIC_BUILD` library has. A
program that answers `true` or `false` itself is believed.

**Starting the game.** Play starts `melee_source` itself, never the package's `Nucleus.sh`: that script
points the game at the unpacked folder's own `User/`, `Replays/` and `port-settings.ini` and remembers
the disc there, and an update replaces that folder. Every place is on the command line instead, the
same options Windows gets, all under `<data>/play`: `--settings-path`, `--user-dir`, `--card-dir`,
`--replay-dir`, `--sysgen-data-dir`, `--log-file`, `--shader-cache`, `--fighters-dir`, and the working folder
for crash files. `--no-remember-iso` is passed only to a program that names it (the Linux 0.1.1 one does
not; only `Nucleus.sh` remembers a disc). `<data>` is `~/.melee-nexus` in a packaged Linux build (or wherever the player moved the app's data).

* The game is started in a session of its own, with the library folders a packaged Nucleus set for
  itself (`LD_LIBRARY_PATH` of the frozen backend or of the AppImage) left out: it loads its own `lib/`.
* A processor without AVX2 is refused before anything starts (`/proc/cpuinfo`), as `Nucleus.sh` does;
  the Linux program may otherwise stop on its first instruction instead of answering `cpu_supported`.
* The built-in Nucleus entry uses the player's Slippi account from where Slippi Dolphin keeps it on
  Linux (`launch.slippi_user_dir_candidates`): `~/.config/SlippiOnline/Slippi`, the mainline build's
  `~/.config/slippi-dolphin/netplay/Slippi`, the XDG data home and the Flatpak's copies; the first
  that holds `user.json` wins. Play refreshes its own account copy at launch. The live Slippi
  account folder is a read-only input. Replays go where Tracker looks (its own folder choice, else
  the Slippi Launcher's `rootSlpPath`, else `~/Slippi`).
* The backend adopts a game that restarts itself and reads its real exit status, including a signal.
  If the status is unavailable after the backend restarts, a current `FATAL:` file identifies a reported
  error, another current crash file indicates a crash, and a session without either is recorded as closed.
* Unlocked project export lists custom fighters under **Left out** on Linux, where the client
  cannot load fighter plugins.

Legacy Windows and Linux releases keep user media beside the program. The updater carries it
forward while those releases still use that layout.

## macOS

Both the app UI and the backend check the running Mac before opening Unlocked. The client
requires native Apple silicon and macOS 15 or later. The `mac-arm64` feed entry
names a `NucleusClient-<v>-mac-arm64.zip` and matching `.manifest.json`. The package root
contains `Nucleus.app`. Play starts `Contents/MacOS/melee_source` inside the bundle and passes
`Contents/Resources/Sys` for games and settings or `Contents/Resources/SysPlayback` for replays.
`Contents/Resources/melee_game.so` is the game library. The client's `--print-info` supplies both
public build flags. Play keeps saved games and settings under the separate app data root, which
defaults to `~/Library/Application Support/SSBM Nucleus` in installed Mac builds.

The sidecar must declare `"platform": "mac-arm64"` and mark the host executable. Every marked file
must be a thin arm64 Mach-O or contain an arm64 slice in a universal Mach-O. The host must be an
executable. Other marked files can be executables, dylibs, or bundles. Play installs those files with mode 0755 and the
other files with mode 0644, following the signed file list. The same signature, URL, path, size
and SHA-256 checks apply. Linux's glibc and AVX2 checks apply only to Linux.

The built-in Unlocked game looks for the Slippi account in
`~/Library/Application Support/com.project-slippi.dolphin/netplay/User/Slippi` and checks the
other supported Launcher layouts. Play refreshes a copy of `user.json` in its own account profile
at launch. Game Settings opens with the same Play profile. Slippi's account folder stays read-only.
The replay directory uses Tracker's existing Slippi settings.
The Mac client can use its linked fighters. Play does not build separate fighter plugins on macOS.

## Publishing a client (owner)

**A new client needs the app it ships with** (owner's rule, 2026-11-30): `--min-app-version` is the
app version this checkout releases (`app/package.json`), and both `client_feed.py` and
`release_to_r2.py` refuse anything else, so an app-side change never reaches a player through an
older app. Publish the client from the app's release commit. An app older than that keeps playing the
client it has (no Update is offered) and its Play page says to update the app first; a fresh install
waits for the app update.

1. Build and pack the client in the client repository (`windows-build/client_release.py`, from a
   clean tree, both parts configured with `-DNUCLEUS_PUBLIC_BUILD=ON`): it writes
   `NucleusClient-<v>-win64.zip` and `NucleusClient-<v>-win64.manifest.json`.
2. Check it and see the commands (signs nothing, reads no credentials, uploads nothing):

       python tools/build/client_feed.py --zip <dir>\NucleusClient-<v>-win64.zip --manifest <dir>\NucleusClient-<v>-win64.manifest.json --min-app-version <X.Y.Z>

   It refuses another kind or file name, a sidecar whose `print_info` is not a release build, a ZIP that
   is not the sidecar's, a `git_dirty` build, or anything the app's own unpacker refuses, and writes
   `app/releases/client/windows/latest.unsigned.json`.
3. Sign and stage without uploading (prints the `aws s3 cp` commands, ZIP and sidecar first, feed last):

       python tools/build/release_to_r2.py --client-zip <zip> --client-manifest <sidecar> --client-min-app-version <X.Y.Z> --dry-run

4. Publish (uploads the ZIP and the sidecar, then `latest.json`, to `client/windows/` in the releases bucket):

       python tools/build/release_to_r2.py --client-zip <zip> --client-manifest <sidecar> --client-min-app-version <X.Y.Z> --require-upload

5. Check: `https://releases.ssbmnucleus.net/client/windows/latest.json` answers the new version.

### A Linux client

The same steps with `--platform linux` / `--client-platform linux`. Nothing here reads or writes
`client/windows/`. Use `--min-app-version 0.10.1` or newer: 0.10.0 has no Linux client code.

1. Build and pack on Linux in the client repository, both halves configured with
   `-DNUCLEUS_PUBLIC_BUILD=ON` (`tools/package_linux_release.py`): it writes
   `NucleusClient-<v>-linux-x86_64.zip` and `NucleusClient-<v>-linux-x86_64.manifest.json` beside the
   `.tar.gz`.
2. Check it (signs nothing, uploads nothing; writes `app/releases/client/linux/latest.unsigned.json`):

       python tools/build/client_feed.py --platform linux --zip <dir>/NucleusClient-<v>-linux-x86_64.zip --manifest <dir>/NucleusClient-<v>-linux-x86_64.manifest.json --min-app-version <X.Y.Z>

   Besides the Windows checks it reads the unpacked `melee_game.so` and refuses one that does not
   export `mu_public_build`.
3. Sign and stage without uploading:

       python tools/build/release_to_r2.py --client-platform linux --client-zip <zip> --client-manifest <sidecar> --client-min-app-version <X.Y.Z> --dry-run

4. Publish (the ZIP and the sidecar, then `latest.json`, to `client/linux/`):

       python tools/build/release_to_r2.py --client-platform linux --client-zip <zip> --client-manifest <sidecar> --client-min-app-version <X.Y.Z> --require-upload

5. Check: `https://releases.ssbmnucleus.net/client/linux/latest.json` answers the new version, and
   `client/windows/latest.json` is byte for byte what it was.

### An Apple silicon client

Use the client repository's `tools/build_mac_release.sh` output with the same app version rule.
Run the check and publisher on macOS. Before feed signing, the publisher unpacks the ZIP, checks
for the host, game library, and Sys resources, and verifies the app's Developer ID Application
signature and notarization. Check the ZIP and sidecar and write the unsigned feed under
`app/releases/client/mac/`:

    python tools/build/client_feed.py --platform mac --zip <dir>/NucleusClient-<v>-mac-arm64.zip --manifest <dir>/NucleusClient-<v>-mac-arm64.manifest.json --min-app-version <X.Y.Z>

For a release, use `release_to_r2.py --client-platform mac` with `--client-zip`, `--client-manifest`
and `--client-min-app-version`. Use `--dry-run` to stage and `--require-upload` to publish to
`client/mac/`. Check the result at `https://releases.ssbmnucleus.net/client/mac/latest.json`.
For an ad-hoc test ZIP, use `client_feed.py --allow-adhoc --base-url http://127.0.0.1:<port>`
with an output directory for the loopback feed.

## Play in stable builds

The only switch is `PLAY_IN_STABLE` in `app/backend/core/gates.py`. It is True starting in app 0.10.0.
With it True, `ship_guard.gate_ships('play')` is true on the build hosts in `gates.PLAY_PLATFORMS`:
Windows since 0.10.0, Linux since 0.10.1, and native arm64 macOS 15 or later. The platform scripts build the
Play frontend (`VITE_PLAY_PREVIEW`), `mex_backend.spec` freezes the `play` package, and the script
writes `releaseFeatures=play` into the packaged manifest (`ship_guard.py gate play --stable`), which
`electron/main.js` reads to open `NUCLEUS_PLAY` when the runtime requirements are met.
The public source drop reads the same switch from the staged commit to include Unlocked's source.
