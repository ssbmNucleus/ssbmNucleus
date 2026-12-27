# 6. Exporting a project

Click **Export** at the top of the Install tab.

![The Export dialog](../img/06-export-dialog.png)

## Pick an output

- **Export ISO**: a playable game. Open it in Slippi Dolphin.
- **Export Patch**: an `.xdelta` that turns a vanilla ISO into your build.
- **Save Bundle**: an `.ssbm` with the patch and HD portraits together, saved to your Patches library. Whoever you send it to imports it and clicks **Play** under **Vault → Patches → Bundles**, and Nucleus builds it against their own clean ISO.
- **Add Unlocked Game** adds a separate Nucleus Unlocked game under **Unlocked → Games**. It starts from your
  clean Melee 1.02 disc and installs supported mods from the project's own files in the game's **Mods** menu.

Send the patch or the bundle. Never share the ISO itself.

## Export as Nucleus Unlocked

Set up **Unlocked** with your clean Melee disc, then close any running game. Open your project
and go to **Install → Export**. Expand **Name, description and cover** to set up the card, then click
**Add Unlocked Game**.

Character skins can bring their portraits, stock icons and voices. Paired Ice Climbers skins,
Pokémon Stadium skins with their four transformations, other stage skins, compatible effects and
complete pause screens can also carry over. **Left out** shows how many custom fighters the export skipped.
Their sounds and announcer calls stay in your project. Custom fighters still work in ISO builds.
Use the game's **Mods** menu
to switch installed mods. Open
**Mods → Manage → Stages** to see a stage skin's Nucleus screenshot on the pedestal when one is
available. A Stadium set shows its base skin's screenshot.

Use **Replace** on a retail costume in the project to keep that color slot with the new look.
Character select skips removed colors. Zelda and Sheik share the same removed colors. Teams
keeps its team color slots, and a fighter with every retail color removed keeps Default.
Online opponents and replay viewers see the retail costume for the slot you picked. Unlocked
lists refused replacements and shared-model costumes with an unknown retail color under **Left out**.

The export result and the Games card show **Left out** for project changes the game couldn't add,
such as edited playlists, changed team colors, stage buttons, installed menu and HUD mods, code
patches, and unsupported changes to stage, fighter and menu records. Nucleus uses the project's
menu install records to detect edits to menu graphics that m-ex rebuilds when you save. The first
export may take a few minutes while Nucleus prepares a clean project for comparison. **Changed** shows
costumes that move to a different color slot.

You can also start from **Unlocked → Games**. **Add a game** opens the project you pick on this screen, and
**⋯ → Edit mods** on a card opens its project on the Install page.

Export the project again to refresh the same card, even after moving or renaming it. The card takes the name and
description you give in that export. Nucleus swaps
in the new Mods catalog after a completed export. You can cancel until the final shelf save starts.
A canceled export, an interruption before the save, or a failed save preserves the current card and
catalog. The card keeps its name, description, cover, saves and replays. Each launch uses the latest shared game settings, and
preferences the game saves during play are merged back when it closes. Choices in the game's **Mods**
folder stay with that card.

## Portraits and memory

Full-size character portraits take up memory on the character select, and too many of them crash it. Nucleus picks a portrait compression for the number of costumes in your build, so a normal export needs nothing from you.

The one time to set it yourself is a build with a menu mod. A custom character-select background or icon grid uses some of the same memory, so a build that was fine on the vanilla menu can crash once the mod is installed. If that happens, open **Advanced** on the ISO or Patch card and lower **Compression** a step. **1.0** is full size; lower is smaller and blurrier. **Color Smash** squeezes further at a cost in quality.

![The Advanced compression setting](../img/06-export-advanced.png)

**HD portraits.** Bundles put tiny placeholders in the ISO and have Dolphin load full-size portraits from a texture folder, which Nucleus sets up for you. Dolphin only; a console can't load them.
