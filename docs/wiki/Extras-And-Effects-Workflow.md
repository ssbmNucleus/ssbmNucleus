# Extras & Effects Workflow

Extras change a character's in-game effects: colors, effect textures, and
Fox/Falco image shines. Saved extras live in the vault and are applied to the
project when you build or install.

Effects shared across large groups are labeled "Shared with many characters";
small groups still show the character names.

## What you can recolor

Almost every character has extras. A few examples:

- **Fox / Falco** — laser (beam core, band, glow, tip), Firefox/Firebird fire,
  shine (hexagon + startup flash + sparkles), Blaster flash, side-B afterimage.
- **Captain Falcon** — Falcon Punch (fire + the fire-bird texture), Falcon Kick
  foot fire, Raptor Boost (including the on-hit uppercut burst).
- **Mario / Dr. Mario** — fireball, fireball aura, cape sparkles, cape cloth,
  tornado, and the up-B coins.
- **Samus** — Screw Attack arcs and rotating swirl, missiles, charge-shot needles, and the charge
  shot ball itself.
- **Zelda / Sheik** — Farore's Wind burst, transform flash.
- **Pikachu / Pichu** — thunder, thunder jolt (ground and air), forward-smash arc.
- **Ness** — PSI Magnet, PK Thunder, PK Fire pillar.
- **Luigi, Bowser (fire breath), Jigglypuff (sing notes), Ganondorf (Warlock
  Punch, Wizard's Foot, Gerudo dragon), Ice Climbers (ice shot), Link/Young Link
  (spin attack), Kirby (stone), Mewtwo (shadow ball, bolts, up-smash)**, the
  sword characters' trails, and more.

Some character visuals need texture or model support that is not currently
mapped as an extra, such as Yoshi's eggs and several Game & Watch articles.

## Creating and recoloring an extra

Open a character in the vault, click **Extras**, and pick a move. A move is
one mod: Up-B is rings and lines, rising charge flames, the main flame, the
fire puffs with their puff texture, and the travel sparkles, saved together
under one name. Fireballs, Fire Breath and Charge Shot bundle their aura,
smoke, texture or ball the same way. Installing the mod installs every part;
Restore Vanilla restores every part.

Click a saved mod, or **Create New Mod**, and the move opens as a full page:
one row per part, top to bottom, each with its own live pictogram of the move
(that part highlighted), its color pickers, and the in-game reference where
one exists. **Recolor whole effect** at the top pushes one color through every
row, keeping each part's relative brightness; adjust any row after. Name the
mod in the header and Save.

Laser, side-B, shine, sword trails, the blaster flash, model extras and the
shield texture keep their own editors, which open as dialogs from the same
cards.

Every pictogram is live: the move's parts are layered into one simplified
illustration and the colors update as you edit. Clicking a shape in any row's
pictogram scrolls to that part's row. Up-B draws the startup scene (rings,
lines, charge flames) for its charge rows and the flight scene for the rest;
Shine separates the hexagon, flash, and sparkles.

The game image stays visible below the selected part's controls. Selecting a part highlights
its location where a mapped reference is available. Older overview crops can
show several parts together without a highlight. The game image uses example
colors; the pictogram uses your current colors. Use **Test in Game** to check the
final appearance, including textures, timing, and lighting.

Open **Recolor whole effect** for a single color or presets. The shared effects
editor preserves relative brightness when recoloring the whole effect. You can
then adjust individual parts in the color list. Click a current-color swatch to choose any color.
Give the recipe a name below the editor and save it.

Textures work the same way. Effects whose color lives in a texture rather than a
color value (Firefox fire, Samus's charge-shot ball, Bowser's fire breath,
Mario's coins, and the cast-shared fire/electric flashes) still present as a
normal color picker — the app hue-shifts the texture to match, preserving its
shading.

Saved extras live in the vault. Installing one patches the effect's DAT file in
the active project, so the recolor is part of the next build you make.

Editing a saved extra updates that recipe and keeps its active selection.
Changing Side-B colors preserves the saved transparency of each layer.
**Restore Vanilla** restores the original color variation across the effect's
records. If part cannot be safely restored, the app reports an incomplete
restore with details instead of claiming success.

## Importing effect files and image shines

Set the original Melee ISO in **Settings**, then use **Import** in the Vault.
Drop an effect DAT, a fighter DAT, or a ZIP. Separate variants keep their
folder names. A single file can add several entries under **Extras**. For
example, Fox and Falco share **Up-B Color** and **Shine Color**, even when
the download replaces the entire model. The card shows a texture, palette,
or color preview from the selected variant when available.

A loose HSDRaw model or particle file has no fighter name inside. Confirm
**Import for Fox / Falco** only for their shared effects. If the download
also includes the complete effect DAT, use that file for the full move.

Under **Install**, open the fighter’s **Extras**, select each saved entry you
want and click **Import Selected**. **Particle Effects** can affect several
moves at once. A new choice for the same move replaces the previous one.
The × on **Currently in MEX** removes that imported model and leaves other
imported moves in place. Remove it first to switch to an editable recolor.
The app leaves fighter scripts and hitboxes alone. A file with no supported
visual change cannot add an effect.

Fox and Falco also accept a PNG or other supported image through the shine image
editor. The image is normalized to the shine texture size. Shield textures use
their own texture import flow. Changing between an image shine and a gradient
restores the selected model shape; fire texture edits preserve an installed
image shine.

Website **Add to Nucleus** links carry the effect type and character. Image-only
shine downloads are imported as images, including files listed only in the
upload manifest. Import one image variant at a time; an archive containing
several candidate images needs an explicit choice. Duplicate detection uses the
same selected payload as the importer.

Falco afterimage models can be renamed or deleted. To use editable colors,
remove the imported model, then select or create a Side-B color extra.

**Unreleased — gun models:** a gun can come from a COLLADA model or from the
fighter file that carries it (`PlFc.dat` for Falco, `PlFx.dat` for Fox). A costume file such as `PlFcNr.dat` has no gun in it; the
app now says so instead of failing silently. Guns built from skinned meshes no
longer stop the game when the fighter loads. **Restore Vanilla** (the × on the
Currently in MEX card) puts the original blaster back from your vanilla ISO.

In the next release, Peach's **Toad** Extra replaces the model she holds up
during her neutral special, and Young Link's **Taunt** Extra replaces the milk
bottle he drinks from during his taunt. Open the Extra and pick **New Model**
to import a COLLADA model or the fighter DAT shown in the editor. Each
replacement applies to every costume color for that fighter.

A fighter DAT imported through **New Model** keeps the model's native
materials, including the milk bottle's transparent glass. **Add to Nucleus**
on a website effect card tagged **Toad** or **Taunt** saves the model to the
matching Extra and keeps those materials. If you previously imported one of
these mods, re-import it from the original fighter DAT to keep its materials.
COLLADA imports can change how layered materials render, including the
bottle's glass.

Young Link's **Taunt** and **Sword Trail** install in either order. The × on
the **Currently in MEX** card for **Taunt** restores the bottle and keeps the
trail colors. An untagged fighter DAT can offer individual Extras and a group
for changes of the same kind. On Fox and Falco, choose **Laser Color and
Side-B Color** to save both recolors. Choose **Gun Model** to save the blaster.

Nucleus checks website downloads and shows the reason when it refuses one.
If several members could be the effect, pick the intended fighter DAT and
import it by itself. You can save **Gun Model** Extras in the Vault before
choosing a project. For **Toad** and **Taunt**, Nucleus checks the model's joints
against a vanilla reference or a compatible fighter in an open project. If an
import reports different joints, use a model for that fighter and game revision.

For any COLLADA model extra, select or drop the `.dae` with its PNG or BMP
textures, or choose a ZIP containing one `.dae` and its textures. If the editor
lists missing files, choose **Add Texture Files** and try the import again.
Choose **Import Without Missing Textures** if you're happy for parts of the
model to appear white. The Vault keeps the textures with the model for later
installs and includes them when you back up and restore the Vault.

## Shared effects

Some effects are shared across characters and surface in the menu **under the
character you'd expect**, with an honest note about what else they change:

- **Fox and Falco** share shine and flight-effect components. Their laser and
  afterimage colors are separate, and Fox's charging flames are Fox-only.
  See [Fox And Falco Shared Effects](Fox-And-Falco-Shared-Extras.md).
- **Mario and Dr. Mario** share cape sparkles and the tornado; **Link and Young
  Link** share the spin-attack trail.
- **Cast-wide common effects** live in a shared file and are edited under a
  representative character: *common fire* (Din's Fire, Bowser Bomb, Roy's Flare
  Blade, and other flames), *common flash* (Vanish, Transform, thunder bursts),
  and the *electric hit-spark* (the flash when an electric-element attack
  connects — Pikachu's shocks, Zelda's lightning kicks, Falcon's knee, the
  shine, and so on). Because these are shared, recoloring one changes that effect
  for **every** character that uses it — the editor's description lists which.

## Game & Watch colors

Game & Watch's costume colors are engine-side: every costume DAT is a vanilla
copy with white materials, and the game recolors him at load from the build's
m-ex "GaW Colors" table (one fill and one outline color per costume slot). A
G&W color mod is therefore a vault skin whose zip carries a `gaw.json` sidecar
(`{"fill": "#AARRGGBB", "outline": "#AARRGGBB"}`; vanilla is black fill and a
half-transparent white outline). Installing, removing or reordering a slot keeps
the table row in step with the costume. Create one with **Create New Color** on
his character page (see [Skin Creator](Skin-Creator.md)).

## Robustness

Extras locate the effect data in the current file rather than trusting a fixed
byte position, so they keep working even after other edits shift a file's
layout. If an extra can't safely find its target, it skips that layer and warns
rather than corrupting the file.

## What "Currently in MEX" shows

On the Install page, picking an effect shows what your project's file holds
right now, found the same way an install finds it:

- **Vanilla** means every color matches the original game.
- **Custom** shows the installed colors. When they exactly match one saved
  extra in your vault, the card names it. A move with parts (Up-B's charge
  flames, a fireball's aura...) gets one extra card per part, each with its
  own Vanilla/Custom.
- **Image effect** means an image shine is installed; the card shows the image.
- **Imported model** identifies an installed DAT effect. A matching Vault entry appears by name when the match is unique.
- **Afterimage model** means a supported Falco side-B model is
  installed. The card names a matching saved extra when one can be identified.
- **Unknown** means Nucleus couldn't find the colors in this project's file
  (for example after another tool rebuilt it). It won't guess. You can still
  install over it or restore vanilla.
- Effects colored by a texture (coins, the charge ball, Firefox's flight
  puffs...) say Vanilla or Custom from the texture itself; the swatch is the
  texture's main hue, so it is marked approximate.
- Model swaps say **Can't detect** for the currently installed model. Pick a
  saved model below to replace it, or (Unreleased) click × to restore the
  original model from your vanilla ISO.
- **Couldn't read** means the file itself couldn't be opened; nothing is
  assumed.
