# L-load alternate fighters

The CSS layout editor lets a base fighter hold an ordered set of alternates.
The player taps L while on the base's cell to cycle through the group. The
implementation follows the idea from ACE Build 2.0.0 and uses Nucleus code.
The original ACE analysis and October 2026 test matrix are in git history.

### Provenance and licence

- The ACE repository ([Chri222k/ACE-BUILD-PUBLIC-](https://github.com/Chri222k/ACE-BUILD-PUBLIC-))
  holds 1.0.1 project data only (no 2.0 data, no source for this file) and has
  no licence file. Its credits document lists character coders (for example
  Mrmariobros222 for Metal Mario; PigsSSBM and Fennel for Luigi & Boo) but not
  the author of the L-press code. The codes in `codes.ini` carry no author tag.
- `AltSlippiCSS.dat` was built with MexTK from [akaneia/m-ex](https://github.com/akaneia/m-ex),
  which also shows no licence file.
- The cut-down boot code comes from the Netplay Community Settings code that
  Slippi distributes.
- With no licence, the default is all rights reserved. Our code is a clean
  re-implementation from the decomp's structures and copies no ACE bytes.
  Credit ACE in the changelog as the prior art for the idea.

## The Nucleus design (built)

The idea is ACE's; the implementation is ours. Store an ordered list of
alternates per base fighter by name, turn the lists into ids at export, and
generate one Gecko code from them. Nothing changes in `MxPt.dat`, the DOL or
any fighter package.

### What the player does

Place the coin on a base fighter and **tap L** to scroll through its list.
With Luigi → [Luigi & Boo, Dr. Luigi, Daisy], each L moves one step:
Luigi → Luigi & Boo → Dr. Luigi → Daisy → Luigi. With one alternate it is a
toggle. The portrait and name switch on the same frame, the coin stays on the
base's cell, and X/Y cycle the current fighter's own costumes. This was the
owner's choice in review ("just scrolling with L, like luigi has 3").

The vanilla CSS code never checks L or R. R could scroll backwards later; it
is not in v1.

### Where the alternates' icons live: tucked icons

The CSS takes the portrait and the costume count from the selected icon's
fighter, not from `c_kind`. An alternate therefore needs an icon slot, but
not a visible one. Each alternate gets a **tucked icon**:

- **Placement:** the same position and scale as its base's icon;
- **No hit box:** a collision size of 0, so the hand can never hover it;
- **Draw order:** listed **immediately before** the base's icon in the icon
  list. Later icons draw on top, so the base covers it. Depth (z) does not
  decide this; list order does.

In game, the grid shows only the base, L's portrait switch is instant, and
the coin does not move, since the tucked icon sits under the base's cell.
This needs no m-ex code change.

Rejected after testing:

- **Visible alternate icons** (ACE's layout). The coin jumps to the
  alternate's cell, and the grid spends a slot per alternate.
- **No icon at all**, with only `c_kind` changed. The match loads the
  alternate, but the CSS keeps showing the base's portrait and name, and X/Y
  cycle the base's costumes.

### Project data

`<project>/nucleus_lload.json`, written atomically like `nucleus_menus.json`:

```json
{"groups": [{"base": "Luigi", "alts": ["Luigi & Boo", "Dr. Luigi", "Daisy"]},
            {"base": "Mario", "alts": ["Metal Mario"]}]}
```

- **Fighter names, not ids.** External ids shift when a fighter is removed;
  this is the convention `vault/climbers/pairs.find_by_name` and the FSM bake
  already follow.
- **Rules:**
  - A fighter is in at most one group, either as the base or as an
    alternate, never both.
  - The base keeps a normal visible icon.
  - Popo, Nana, Sheik, the specials and the NONE placeholder cannot be
    alternates.
- **Not `subCharacter`.** That field describes how a pair spawns in a match,
  not the CSS.

### UI

- **CSS layout editor's icon list** (`CssLayoutEditor.jsx`,
  `CssLloadAlternates.jsx`): every eligible fighter's row has a **+ L**
  picker on the same row. A fighter's alternates show as indented rows under
  it (L1, L2, ... with their icon, ▲▼ to reorder, × to remove), and **+ L**
  stays on the row to add more. Each change saves at once, then the grid
  re-fits over the visible icons; a "Saving L alternates..." line shows
  meanwhile. Base icons carry a small "L" badge on the canvas and in the list,
  and the editor never draws tucked icons. `IconReorderList` gained two
  optional hooks for this (`renderRowAction`, `renderAfterRow`); the SSS
  editor does not use them.
- **Later:** a "install as L alternate of ..." choice on install.

### What install and export write

- **Editing a group:** writes `nucleus_lload.json`.
- **Export** (`projects/install/export_job.py`, right after the Any Climbers
  block): a new module shaped like `vault/climbers/engine_code.ensure_code`.
  1. Resolve names to external ids (`groups.normalize`, the one place that
     decides which groups are in effect). Drop entries whose fighters are
     gone, and groups whose base has no CSS icon. Each drop becomes a warning
     in the export result.
  2. **Tuck:** make sure each alternate has exactly one icon. That icon gets
     its base's position and scale, a zero hit box, and a place immediately
     before the base in the icon list. Write it with `set-css-layout`, and
     only when something changed.
  3. Take the final icon numbers from the tucked list itself.
  4. Build the C2 code: fixed instruction words (assembled once with
     devkitPPC and committed, like `gen_engine_code.py`) plus the group
     table. No assembler runs at export.
  5. `add-code` if missing; rewrite and `sync-codes` if stale (add-code skips
     an existing name); remove it when there are no groups, and untuck the
     former alternates. If the step fails, the export says so in its
     warnings.
- **Grid reflows, without a fork change:** MexCLI's `Template.Apply`
  (add/remove/duplicate fighter) places every icon, tucked ones included, and
  resets hit boxes. So alternates are recognised by group membership, never
  by hit box. Every `POST /menus/css/layout` re-tucks them, and the editor's
  auto-grid (`computeAutoCssLayout`) lays out only visible icons. A reflow
  therefore never leaves an alternate showing or a hole where one sat.
- **Test-in-game builds** don't run the step: they use a fresh temporary
  project with one mod, which never has groups.
- **Removing a fighter** drops it from its group (or the whole group, if it
  was the base), independently of the icon repair below.
- **Locking:** both layout writes (`POST /menus/css/layout` and
  `/menus/css/lload`) take the project's build session, so they wait for a
  running export. The L code bakes icon numbers in at export, so a layout
  change can't slip in between.

### The runtime code

One C2 at `0x80263334`, the same CSS proc hook ACE uses. Our pinned m-ex
codes don't hook that address; they hook the same proc at `0x80262FFC` and
`0x80263050`. Every CSS frame, for each open door:

1. Continue only if L was newly pressed.
2. Find the group that contains `c_kind` and take the next entry, wrapping to
   the base.
3. Write that entry's external id to `c_kind` and its icon to `sel_icon`.
4. Reset the costume to 0 and step past taken costumes with the CSS's own
   duplicate check (`0x8025DAA0`), bounded by the fighter's costume count.
5. Call the CSS's own portrait redraw (`0x8025DB34`), play
   `lbAudioAx_80024030(2)`, and clear the L bit.

Notes:

- **Why not ACE's fake Y.** m-ex hooks inside both of those CSS functions,
  so calling them directly is m-ex-aware. The fake Y redraws only when the
  costume number changes (seen in game).
- **Costume.** The match takes it from `players[p].color`, which the CSS
  copies from the door when it exits.
- **Table.** Groups are `{count, then count × {external id, icon}}`, ending
  with a count of 0.
- **Size.** The clean-room code with two groups (five entries) assembles to
  408 B.

On a project made from an existing m-ex build such as ACE, the source build's
whole `codes.gct` is adopted as the "m-ex core", and its `codes.ini` entries
are disabled for reference. ACE's L codes therefore cannot be removed through
`codes.ini`. Our code comes later in `codes.gct` at the same address, so it
replaces ACE's Think hook, and only ours runs. This was verified in game on
the ACE base.

### How it meets existing features

- **Clones.** Nothing new. The alternate loads exactly as a direct pick, and
  the item-only clone patch is per fighter. Metal Mario ran without Mario in
  the match.
- **Custom characters and ACE imports.** ACE 2.0's alternates import as
  ordinary characters. The scan cannot read pairings out of compiled code.
  Optional, later: a hand-checked table of ACE 2.0's six pairs that pre-fills
  "suggested L groups" when the scan recognises ACE 2.0.
- **Ice Climbers and Any Climbers pairs.** L changes only the CSS selection.
  The partner spawns at match load from the chosen fighter's own
  `subCharacter`, so scrolling to or from a climber pair is the same as
  picking its icon. Not yet tested in game.
- **Zelda and Sheik.** Unaffected; Sheik is chosen by holding A as the match
  starts.
- **Random select.** Not tested. If m-ex's random pick can land on a tucked
  icon, random could choose an alternate. That would be acceptable, but it
  should be checked.
- **Memory and roster size.** The CSS loads every fighter's portraits whether
  or not it has a visible icon, so an alternate costs the CSS heap and counts
  toward the Slippi roster advisory exactly as today.
- **Replays and Tracker.** The replay records the alternate's id, as for a
  direct pick.
- **Slippi online.** Not covered by v1. Both players need the same build, and
  the online CSS is untested.

### Remove-fighter icon bug: worked around in Nucleus

In the `ssbmNucleus-mex` fork, `MexProject.RemoveFighter` points the removed
fighter's icons at external id 0 (Captain Falcon). `RemoveFighterCommand` then
deletes the **last** icon whose fighter is 0. If Falcon's icon comes later in
the list, Falcon's real icon is deleted and the removed fighter's icon stays,
now showing Falcon. Removing a fighter with no icon always deletes Falcon's.

`remove-from-project` now snapshots the icons before `remove-fighter` and
restores them afterwards (`export.repair_after_remove`): the snapshot minus
the removed fighter's icons, with higher ids shifted down by m-ex's own rule.
It also drops the fighter from its L group.

Checked with a real removal on the ACE copy. Removing Daisy, a tucked
alternate, made MexCLI delete Falcon's icon (index 39) and leave Daisy's slot
pointing at Falcon. The repair put Falcon's icon back in place. The fork
itself is unchanged.

## Verification

The October 2026 ISO run exercised a multi-alternate Luigi group saved and
exported by the app. Tucked icons kept the coin in place and updated portraits
and costumes; the selected alternate loaded into the match. The test matrix
covered port 1. Ports 2–4, teams, Ice Climbers, random select and reflow after
tucking were outside that run.

Open design questions are whether the ACE scanner should propose its pairs
as groups and whether R should scroll in reverse.
