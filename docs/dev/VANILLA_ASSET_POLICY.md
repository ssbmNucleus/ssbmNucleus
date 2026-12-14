# Vanilla Asset Policy

**The rule: SSBM Nucleus does not ship Nintendo game data. Every vanilla asset
comes from the user's own Melee ISO, extracted on their machine at first run.**

The owner's rule since 2026-11-19, in his words: "NO ASSETS THAT CAN BE
EXTRACTED FROM THE GAME SHOULD SHIP IN THIS." It is about the desktop app.
The phone app and the website are separate builds and are no reason to bundle
anything here. What still ships is listed in §2.

This document records how that works, what is deliberately bundled anyway, and
how to audit a build.

---

## 1. Architecture: bring your own ISO

`backend/shared/vanilla_extract/first_run_setup.py` runs once, against the ISO the user supplies. It
shells out to `mexcli create` to extract the ISO into a temp project, then
populates the user's writable directory from it.

The phases, in order:

| Phase | What it does |
|---|---|
| 0 | Copy bundled assets (Sheik PNGs only — see §2) — production builds only |
| 1 | Extract the ISO via `mexcli create` into a temp dir |
| 2 | Copy per-costume assets: the costume `.dat`, `csp.png`, `stock.png` |
| 2a | Copy the CSP reference bank (28 fighter-data and 124 costume DATs, flat) into `<storage>/test-base/files`, listed in `<storage>/test-base/csp-references.json`. `generate_csp` reads every vanilla DAT it needs from here |
| 2b | Stage built-in custom fighters from the extracted game |
| 3 | Copy stage images |
| 4b | Derive the Slippi bone-reference tables straight off the disc |
| 4c | Derive the menu reference art from the temp project: HUD glyphs and slot manifests, pause textures, series emblems, and every versus stage's select-screen icon and banner (`menu_refs.py`) |
| 5 | Extract menu sounds from `main.ssm` via HSDRawViewer |
| 5b | Seed each character's pristine voice/SFX bank into the vault |

**Portraits, stock icons, costume DATs, stage images and menu sounds are all
produced here, from the user's own copy of the game.** They are not shipped.
This is the part of the design that works, and it should be the destination for
anything currently bundled that doesn't have to be.

Three other paths derive assets outside setup:

- **Project open** derives whichever menu-reference sets are still missing
  (`core.state.set_project_path` → `menu_refs.missing_sets()`), so an install
  made before a set existed heals itself. It never re-derives a set that
  exists, because the opened project may be modded.
- **App start** does the same from the known vanilla ISO
  (`menu_refs.derive_missing_at_start`, a background thread 20 s after start;
  not in worker children): from the pristine test base when one is already
  built for that ISO, else from a temporary `mexcli create` project (about
  1.4 GB in the temp folder, deleted afterwards; skipped below 3 GB free).
  A pass that cannot finish records the ISO and the sets it still lacks in
  `menu_refs/.iso_attempt.json` and is not repeated for that pair; a project
  open still tries. A pass takes only the sets still missing once it holds the
  derivation lock, so a project open and the start pass never overwrite each
  other's set.
- **DAS install** rebuilds each alternate-stage loader from the user's own
  vanilla stage root with a shipped xdelta patch
  (`projects/install/das_loaders.py`).
- **Tracker sprites** (`tracker/video/sprites.py`) are read on first request
  straight from DATs extracted out of the recorded vanilla ISO, with the
  pure-Python HSD reader: Randall's faces (`GrSt.dat`), the shine
  (`EfFxData.dat`) and Watch Lite's damage HUD (`IfAll.usd`: the damage
  digits, the percent sign and the 16 series emblems). Without an ISO the
  viewer draws vector digits instead.

## 2. What is deliberately bundled, and why

**What still ships that came from the game** (owner's call, 2026-11-19). These
are small, and none of them is a file you could extract from the disc:

| Item | What it is |
|---|---|
| `frontend/public/extras/pictograms/*`, `extras/references/*` | Extras effect pictograms and reference screenshots: captures of gameplay |
| Watch Lite's data tables (`tracker/tools/charmaps.json` and friends) | Numbers, partly read from RAM, which no extraction can reach |
| `backend/assets/hud_vanilla/manifest_{usd,dat}.json` | IfAll slot fingerprints (dimensions, formats, md5s) |
| `utility/DynamicAlternateStages/*.xdelta` | Six patches, one per DAS loader: only what DAS changed, applied to the user's own vanilla stage root |

Beside these, Sheik's portraits ship and are not game data at all (below), and
neither is `backend/data/clone_engine.dat` (m-ex code). Both are load-bearing;
don't "clean them up".

**Sheik portraits** — `utility/assets/vanilla/Sheik/**/*.png`

Vanilla Melee has no separate Sheik portraits, so there is nothing in the ISO
to extract. These are custom-authored artwork. `PRESERVE_CSP_CHARACTERS =
["Sheik"]` makes Phase 2 skip Sheik so extraction can't overwrite them, and
`_copy_bundled_sheik_assets()` stages them in Phase 0.

Note `.gitignore:61` excludes `utility/assets/vanilla/Sheik/**/*.dat` — the PNGs
are ours, any `.dat` in there would not be.

Menu sounds come from the user's `main.ssm` in Phase 5. The development sound
folder is outside the release manifest.

## 3. Enforcement

As of `8c218db` (2026-08-18) the rules live in **one** place and all three
platforms run them.

- `tools/build/ship_rules.json` — declarative rules. `stage[]` (per-platform
  copy manifest), `scrub[]` (what is deleted *from the stage*), `verify[]`
  (critical artifacts that must survive), `embedded_roots[]` (trees PyInstaller
  folds into the exe), `detect[]` (categories and severities). Every rule
  carries a `why`.
- `tools/build/ship_guard.py` — stdlib-only engine, subcommands
  `stage` / `scrub` / `scan`.

`build.bat`, `build-linux.sh` and `build-macos.sh` all now stage → scrub →
verify → scan → `electron-builder --projectDir <stage>`. `mex_backend.spec`
imports its exclusions from the same rules instead of keeping a second copy.

`scan` reads `.asar` archives and the backend exe's embedded trees, so it works
on shipped artifacts and not just on stages. `stage --rehearse` validates rule
edits in seconds without a full build. `scrub` refuses to touch any directory
lacking the `.nucleus-package-stage` marker.

### Severities

- **BLOCK** — no override exists. Retail game data and unreleased content.
- **REVIEW** — assets awaiting a disposition decision. Fails the build by
  default. `NUCLEUS_ALLOW_UNRESOLVED_ASSETS=1` downgrades REVIEW for a local
  build and stamps it *"FOR LOCAL USE ONLY. DO NOT PUBLISH."* A release build
  must be green **without** the override.
- **NOTE** — reported, non-blocking. Currently the shipped HSDLib source tree.

## 4. Derivation constraints

- Derive HUD and pause references from a pristine m-ex project. m-ex adds
  an `Eblm_matanim_joint` root to IfAll, and the installer uses the project's
  global texture indices. Keep the bundled slot fingerprints for install.
- Derive bone references from the ISO, including symbols outside the ordinary
  roster such as Kirby's copy hats. The validator copies these transforms into
  costumes. The first-validation provider serves installs that predate setup
  derivation. Without a reference table the validator can report an unsafe
  costume as safe. See `tests/backend/test_bone_tables.py` for the private
  byte-exact oracle.
- Render CSS and SSS backdrops from `MnSlChr.usd` and `MnSlMap.usd` with
  HSDRawViewer. They are composed scenes with a camera, lights and fog.
  The menu backdrop routes serve a cached render keyed to the source and
  render version. The editors draw a plain panel if the render is unavailable.
- Rebuild DAS loaders from the user's vanilla roots. Both source and output
  hashes have to match. The loader code owns the expected hashes and cache.
- The old retail Fox and Marth CSP regression fixtures are absent in a clean
  checkout. Use first-run derivation for any replacement baselines.

## 5. Audit history

The August 2026 audit and November 2026 removals are in this page's git
history. Preflight checks stage and scan in all three platform scripts. Audit
the files folded into the backend binary as well as the Electron stage.

## 6. Re-auditing

Check opaque files by byte-matching candidate files against a
retail ISO. Sample non-uniform 128-byte blocks and check the fraction that
appears verbatim.

Audit the **built artifact**, not the source tree — unpack the NSIS
`app-64.7z` and parse `app.asar`, and extract the AppImage. The working tree
and the shipped payload differ per platform, which is the whole problem.
