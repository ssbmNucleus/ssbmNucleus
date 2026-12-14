# m-ex Build Limits (empirical)

These bounds come from the 2026 costume and DAS ladders in Slippi Dolphin.
Use them as measured bounds for the tested builds. The earlier probe scripts
are in git history at `60e616a59^`.

| Budget | Observed limit or range |
|---|---|
| Costumes on one fighter | 255. The serialized count wraps at 256. |
| Total costumes | CSS texture memory. About 510 uncompressed, about 1150 with auto-compression in offline VS CSS, and healthy through 1500 with auto-compression in online CSS. |
| GameCube disc | 1,459,978,240 bytes for console and SD loaders. Dolphin booted larger images. |
| ISO format | About 4 GiB, from 32-bit byte offsets. |
| DAS variants on one stage | Healthy through 2048. The test with 4096 exceeded the ISO size limit. |
| Added fighter effects | A separate 64-slot effect table, with slot 30 reserved. Pinned MexCLI deduplicates by content and rejects overflow. |

## 1. Costumes per fighter

Fox loaded costume 254 correctly with 255 installed. At 256, the count byte
wrapped to zero and every selection loaded costume 0. At 260, only 0–3 loaded
as selected. The six-bit costume field in post-match standings does not
constrain in-match selection. The runtime costume ID for the original probe
was read at fighter struct offset `+0x619`.

## 2. CSS memory and disc space

The CSS loads one portrait per costume. At compression ratio `r`, the
portraits are about `136r × 188r` pixels. Adding costumes consumes both
texture space and table space. Duplicate costumes froze around 512 with full
portraits and distinct ones around 510. With auto-compression, the same ladder
ran past both counts. Online CSS was still healthy at 1500, so that number is
a tested floor for the ceiling. Retest with the intended roster and CSS mode.

`core.helpers.calculate_auto_compression` chooses the export ratio and
`DiscUsageIndicator.jsx` shows the CSS and storage budgets. The HD texture-pack
path shrinks the ISO's portraits and loads replacements at runtime. It still
needs texture memory for each loaded portrait.

Use `devtools/stress_build.py` to create a count ladder and
`devtools/fps_batch.py --mode offline|online|both` to compare the CSS paths.
The online probe leaves the CSS before matchmaking. Its result measures CSS
health. Controlled 46-, 54-, 64- and 65-fighter builds reached offline CSS.
The reported Slippi desync risk above 63 fighter entries is a separate
compatibility question.

Free space replaces the 28 known vanilla movies with valid stubs
(`core/movie_stubs.py`). The measured gain was 791 MiB. Game paths open those
files by name for classic endings, the attract loop and Data → Movies.
`MvOpen.mth` needs a longer stub to carry the attract timer. MexManager also
expects trophy data when opening a workspace.

## 3. DAS and the 4 GiB ISO wall

A no-button DAS selection draws from the full variant directory. Dream Land
entered a match with 1024 variants at 1461 MiB and 2048 at 2360 MiB. At 4096
variants the image was 4168 MiB and failed to boot. The format's 32-bit byte
offsets explain the failure. Stage variant files do not consume CSS costume
portrait memory.

## Single-player fighter fields

MexCLI fills missing per-fighter single-player references when saving the
workspace (`MexFighterSinglePlayer.cs`). An Adventure cutscene can assert
if the fighter has no ViWait symbol. Ending and congratulations scenes can
crash if their files are missing. The compiler resolves the ViWait root from
the fighter's own demo archive and uses available donor, Mario or other
fighter media for missing endings. The demo archive itself still has to exist.
