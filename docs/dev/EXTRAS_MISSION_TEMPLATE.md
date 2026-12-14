# Extras Mission Template

Run one character at a time through MAP, WIRE, and EYEBALL. Use the audit
guide for status and the in-game testing guide for harness setup.
See [Extras audit](EXTRAS_AUDIT.md) and [In-game testing](INGAME_TESTING.md).

## Pipeline

- **MAP-STATIC** inventories particles and model regions, compares verified reference
  mods, and cross-references move and effect IDs against the decompilation. Prepare
  a character spec and an effect probe JSON covering the candidates. Static work
  can overlap across characters.
- **MAP-LIVE** runs the probe spec and reads each capture before marking a layer
  verified. Flag ambiguous captures and untested scripts in the spec. MAP writes
  the spec and probe inputs.
- **WIRE** updates `app/backend/core/extra_types.py`, regenerates
  `app/frontend/src/shared/data/extraTypes.generated.js` with
  `python tools/build/generate_extra_types.py`, and wires the editor, card preview,
  `ExtraPreviews.jsx` dispatcher, and `devtools/extras_audit.py` capture hints.
  Update audit and reference rows, run Python and JSX checks, then run
  `python devtools/extras_audit.py --char <character> --extra <id> --colors <spec>`
  from `app/backend`. Report the capture paths.
- **EYEBALL** compares the final captures to the spec, checks the placement of each
  layer, and records the visual verdict in the audit. Run WIRE serially because it
  edits shared files. Serialize MAP-LIVE and final verification because both use
  Dolphin.

One Dolphin at a time. Close Slippi and stop only the process the mission starts.
Work from copied test data and leave `storage/test-base/files` intact. Use
600-second outer timeouts for exports and boots. Verify that the capture exists
before reviewing it. Use `ART_ROOT` from the audit runner or its printed capture
path. Record the result and any unresolved observations in the spec.

## Mapping spec

Write `research/docs-research/effect-maps/<char>.md`. For each extra, record its
ID, name and target file. For each layer, record the ID, format, verified file
offsets, vanilla bytes, visible role, verification method and capture path. Add
the move and frame window for `AUDIT_HINTS`, anti-colors, and the editor grouping
for `_c1` and `_c2` channels. Document shared-bank findings separately from
fighter-specific layers and keep untested leads visible.

Start with `python shared/rendering/ptcl_parse.py <Ef*Data.dat>` from
`app/backend`. `--models` adds model-region blocks, `--json` exports the
inventory, and `--verify` runs the parser's ground-truth check. Use the
effect ID minus `EffectIDStart` to find a candidate particle script, then check
the fighter's `efSync_Spawn` call sites. Name a layer after its anti-color is
visible in the capture. [Probe spec example](../../app/backend/probes/effect_probe.example.json)
and [particle format](../../research/docs-research/PTCL_FORMAT.md).

## Mapping and verification rules

- Marker-check every cited offset against the vanilla file (lesson 1). A
  070707 marker uses +4 for the main color and +8 for the glow. For a CF
  primary, the EnvCol at color position +7 can dominate the sustained tint.
  Inventory both channels and compare reference mods against a known base hash
  before interpreting their diffs.
- Verify each record's reset value. Split grouped offsets when their vanilla
  bytes differ. Pick an anti-color far from each operand's own hue. Check the
  affected region by eye and check the built bytes when a capture looks unchanged.
  Load-time effects need a build-path check before you close the lead.
- Use bag captures for effects that require contact. Set `bag` and `bag_pos` in
  `AUDIT_HINTS` and use `bag_pin` when knockback moves the target out of reach.
  In the mapping probe, set `bag.char`, `bag.dx` and `bag.pin` in the spec.
  Confirm contact from the target's damage state. Use the same bag for the
  vanilla control and an empty whiff for a tether's travel effect.
- Pick the character and frame window that actually show a shared-bank effect.
  Use the hit frame for impact effects and place transform or sleep-producing
  moves last in a multi-move probe. Recenter after displacement.
- Reuse the supported grab, air-special and rapid-jab recipes in
  `shared/ingame/moves.py`. Rapid jab uses a one-frame-on, one-frame-off A
  input. Use a dash or pivot grab for Link's tether. For a charged-shot
  release, schedule the charge and re-press in the probe's input events.
- For copied specials use the effect probe's `kirby_copy` spec or frameshot's
  `--kirby-copy <donor> --bag <donor>`. The donor's data must load in the match.
  Arm bootstrap code patches before the first spawn compiles them.
- Prefer dynamic offset finders. A native model or texture re-save can move
  fields. Use the guarded relocation path and pass `make_write_safety` through
  new patch paths (lesson 18). Update the audit patch branch when adding a
  special patch format. Check whether a model, particle or texture belongs to
  another bank before deciding that an effect is unpatchable.
- Keep a texture part with its owning editor. Reuse the sibling texture dispatch
  in the backend and preserve stored absolute hues using the existing
  `vanilla_hue`. A color whose hue equals an old saved hue must produce the
  same shift. For texture regions, validate bounds and verify the whole blob
  with a contrasting checkerboard capture.
- Check free space if MexCLI reports an export but the ISO hangs before the
  menu and its file table is unreadable. The isolated harness User folders
  can accumulate several gigabytes.

## Editor polish pattern

Use `useBespokeSimpleMode.js` and `relativeRecolor.js` for a single effect
color picker. Rotate each layer in HSV while preserving its saturation and
value. Keep achromatic layers neutral. Advanced controls keep their individual
layer bindings. When saving a summary picker, give explicit layer colors
precedence and keep the saved `modifications` shape.

Bind preview elements to their observed layer keys in
`vault/extras/previews/` and the modal. Use the verified capture to place each
element and show unwired elements in their vanilla colors. Register per-layer
crops and summary aliases in `pictograms.js`. Check that each crop isolates
its layer and parse the touched JSX.
