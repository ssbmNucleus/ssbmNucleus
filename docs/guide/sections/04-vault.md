# 4. The Vault

Four pages, switched with the buttons under the tabs: **Characters**, **Stages**, **Menus**, and **Patches**.

![The Vault page switcher](../img/04-mode-toolbar.png)

## Characters

![The Characters grid](../img/04-characters-grid.png)

Click a character to see their skins. The character name, **Back to Characters**, and the toolbar stay at the top as you scroll through the skins.

![A character's skins](../img/04-character-detail.png)

- **Drag** cards to reorder them (in **Custom** sort), or right-click to send one to the top or bottom.
- **Sort** A–Z, by date, or by colour.
- **Folders** group skins. Drag skins in and out.

### Editing a skin

Click a card to open the editor. Click the name to rename it. Every change applies immediately.

![The edit costume dialog](../img/04-edit-costume.png)

- **Portrait** and **stock icon**: replace with your own image or have Nucleus generate one. Stock icons come in two styles, a recolour of the vanilla pixel icon (in the costume's main colour, the way Melee's own alt icons are) or a 3D render of the model's head; skins whose head is reshaped get the 3D head automatically. Hover either image for **Export**.
- **Slippi safety**: retest or override. See [Slippi safety](07-slippi.md).
- **View 3D Model**, including in motion with the character's real animations.
- **Test in Game**: play the skin on Battlefield in a temporary ISO. See [Test in game](05-install-tab.md).
- **Show in Folder** selects the skin's ZIP in your system file manager. This also works from the skin editor for a custom character.
- **Delete**.

### Portraits

Portraits are the character select pictures (CSPs). Hover a skin's portrait for **Portraits**, **Pose** and **Retake CSP**.

**Portraits** shows the original and any alternates. Click one to make it active, add an alternate from an image, or replace the original. Hover any of them for **Export**. An HD tag marks portraits that also have a 4x copy for texture packs.

![The CSP manager](../img/04-csp-manager.png)

**Poses** change how portraits look. **Create New Pose** opens the character in a 3D viewer: pick an animation and frame, adjust the camera, and save. The **Model** button there swaps the vanilla model for any skin in the vault.

**Pose** on a skin's portrait takes the picture with any saved pose and makes it the one the skin shows, or opens the pose maker on that skin's own model.

![Creating a pose: Fox's taunt in the viewer](../img/04-pose-editor.png)

Click a saved pose to render every skin of that character with it, so the whole select screen matches.

![Every Fox skin rendered in the same custom pose](../img/04-pose-grid.png)

**Bulk Retake CSPs** above the character grid renders portraits across every character at once, with presets for skins missing a portrait or an HD portrait. You review each before/after pair before anything is saved.

![Batch portrait generation](../img/04-bulk-csp.png)

### Exporting skins

Choose **Export skins** beside **Bulk Retake CSPs** above the Characters grid, or in **Settings → Nucleus → Tools & Vault**. The chooser groups skins for regular fighters by character. Pick individual portrait cards, use **All** beside a fighter, or choose **Select all**. Choose **Export** and pick a local folder for the ZIP. You can cancel until **Saving ZIP…** appears. The result names any skins it skipped, including a missing Nana when it could save Popo.

Drop the ZIP into the Vault to import the skins. If the Vault already has an identical Nana costume file, Popo is paired with that copy. For skins that belong to a custom fighter, use that fighter’s **Export ZIP**.

### Skin Creator

**Create New Mod** on a character's page. Start from any skin or a vanilla costume.

To change the shape of a saved skin, click its pencil and choose **Edit model** beside **Edit Textures**. Select a part on the model or in the list. Hide it, move it with the X, Y and Z sliders, or adjust **Scale**. To swap it, choose another Vault skin of the same fighter and check **Use matching part**. Only that part changes, so you can take one glove and leave the other. **Edit all parts with this texture** changes them together. The skins must have the same part layout.

**Save as new skin** keeps the original. Saving model edits requires Blender from **Settings → Nucleus → AI → Model import tools**. For Ice Climbers, choose Popo or Nana. Each save copies both climbers. To edit the second climber, open the new copy.

- **Recolour** with the palette: it groups the costume's colours and shifts each group's hue while keeping the shading. **Materials** edits material colours, opacity and shininess.
- **Paint** on any texture with pencil, eraser, bucket and a **replace** tool that swaps every pixel of one colour across the texture. Select an area to keep tools inside it. Or export a texture as PNG, edit it elsewhere, and import it back.
- **Layers** with opacity and blend modes, kept for the editing session and flattened on save.
- **Reference** holds a picture you are matching; click it to eyedrop a colour or pull out its palette.
- **Preview** on the real 3D model, in motion. Picking a texture flashes it on the model so you can see what it paints.

After **Edit Textures**, click **Save**. Enter a name and press Enter for **Save as new skin**, the default. **Save over this skin** keeps the original name, slot, order and sound pack. It updates the main portrait and stock icon when available. Install the skin again to update an existing project.

To go back one save, choose **Undo last save** right away or reopen **Edit Textures → Save** and choose it there. **Restore previous skin** closes the editor and discards unsaved edits. Vanilla, bundled or read-only skins only offer a new copy. Ice Climbers save together. If Nana is shared with another skin, save the pair as a copy.

![The Skin Creator](../img/04-skin-creator.png)

Mr. Game & Watch has no textures, so his page has **Create New Color** instead: a fill and an outline colour.

### Effects

Use **Extras** on a character's page to recolour effects such as Fox's laser and shine, or to replace models such as Peach's Toad.

For a downloaded effect, set your original Melee ISO in **Settings** and use **Import** in the Vault. You can drop a fighter or effect DAT, a ZIP with separate variants, or a loose HSDRaw model. A loose model number does not identify a fighter. Choose **Import for Fox / Falco** only if the author made the file for their shared effects.

Look under the fighter’s **Extras**. A file can add several moves and a **Particle Effects** entry shared by several moves. In **Install**, select the fighter, open **Extras**, choose a move and a saved entry, then click **Import Selected**. Repeat for each part you want. Use × on **Currently in MEX** to remove a model without removing a different move. Imported models can be renamed or deleted.

To make a recolor, pick an editable effect and **Create New Mod**. Click a part of the diagram and set its colour; the in-game picture highlights the part you're on. **Recolor whole effect** shifts everything at once.

![The effect editor](../img/04-extras-editor.png)

Saved effects install into a build like anything else. The editor identifies shared effects. Fox and Falco have separate laser colors.

For a model extra, open its card and select **New Model**. Import a COLLADA model or the fighter file listed in the editor. You can then install the saved model from that fighter's Extras in your project. One replacement applies to all of the fighter's costume colours.

Peach's **Toad** replaces the model she holds up during her neutral special. Young Link's **Taunt** replaces the milk bottle he drinks from. On the website, choose **Add to Nucleus** on an effect card tagged **Toad** or **Taunt** to save it to the matching Extra. Imports from a fighter DAT keep the model's in-game materials, including the milk bottle's glass. If you previously imported one of these mods, re-import it from the original fighter DAT to keep its materials.

Install Young Link's **Taunt** and **Sword Trail** in either order. **Restore Vanilla** on **Taunt** restores the bottle and keeps the trail colors.

When Nucleus asks which Extras to import from an untagged fighter file, choose an individual Extra or a group of detected changes of the same kind. For example, **Laser Color and Side-B Color** saves both recolors on Fox or Falco. **Gun Model** is its own choice.

Save a **Gun Model** in the Vault before choosing a project to install it into. Nucleus checks joint compatibility for **Toad** and **Taunt** against a vanilla reference or a compatible fighter in an open project. If the import reports a mismatch, use a model made for that fighter and game revision. If a website export offers several possible fighter files, import the intended DAT by itself.

For textured COLLADA models, select or drop the `.dae` and its PNG or BMP files together. You can also use a ZIP containing one `.dae` and its textures. If the editor lists missing files, choose **Add Texture Files** and try again, or choose **Import Without Missing Textures** to continue. The Vault saves the textures with the model and includes them in Vault backups.

## Stages

The six tournament stages each hold a set of alternate looks, called variants. Everything else is under **More Stages**.

![The Stages grid](../img/04-stages-grid.png)

Click a stage, then a variant to edit it: screenshot, name, and a Slippi status you set yourself. A mod that came without a screenshot gets one from **Bulk Render Screenshots** above the grid, which draws every variant you tick offline in about a second each. **Capture Screenshot** on a single variant does the same through a real game boot.

The stage name, **Back to Stages**, and the toolbar stay at the top as you scroll through variants.

![A stage's variants](../img/04-stage-detail.png)

In game, every installed variant is available on its stage; you hold a button on the stage select to pick one. See [Building your game](05-install-tab.md).

### Stage Creator

**Create New Mod** on a stage's page opens the stage in the creator. Paint or recolour its textures with a live 3D preview and its animations playing. Saving makes a new variant in your Vault.

![The Stage Creator on Battlefield](../img/04-stage-creator.png)

### More Stages

Skins for the 23 stages outside the tournament six live here and import like anything else. Installing one replaces that stage's look, or **Add as new stage** keeps the original and adds the skin as its own stage-select entry.

### Custom stages and custom characters

Whole new stages and fighters (Sonic, Wolf, Giga Bowser and friends) get their own slot on the select screen. Choose **Custom Characters** on the Characters grid or **Custom** on the Stages grid. Giga Bowser is built in; click his greyed-out card once to set him up.

![Custom characters](../img/04-custom-characters.png)

Click the **pencil** on a saved custom fighter to open **Character Creator**. In **Moves & hitboxes**, pick a move, its part and a hit. Edit damage, angle, knockback, size or offsets, then choose **Review changes**. **Save over this fighter** makes one automatic backup. Use **Save & share → Undo last save** to restore it, or choose **Save as new fighter** when reviewing to keep both versions. Saving only changes the Vault. Install the edited fighter again to update a project.

**Save & share** downloads one ZIP with the fighter, costumes, portraits and stock icons. Import it into another Vault with **Import**. The pencil needs a complete fighter with readable move data. Skin ZIPs only change appearance. The five pages marked **View only** show the stored files, cues and artwork.

**New Climbers** builds an Ice Climbers-style pair from any two fighters: pick a **Leader** and a **Partner** and click **Create Pair**. You control the leader and the partner follows. Combinations the game can't handle are dimmed with the reason. The pair is an ordinary custom character from then on.

## Menus

Menu mods change the select screens and the in-game HUD. Pick a kind in the sidebar; each has its own grid.

![The Menus page, showing character-select backgrounds](../img/04-menus-grid.png)

- **Character Select**: icon grids, the background, and the player-port doors.
- **Stage Select**: the background.
- **In-Game HUD**: pause screen, damage percent font, and the Ready / Go / Game graphics.

Install one from the Menus view of the Install tab (see [Building your game](05-install-tab.md)). In game it replaces that screen outright:

![A custom character-select background in game](../img/04-menu-css-in-game.png)

![A custom stage-select background in game](../img/04-menu-sss-in-game.png)

Hover a card to rename, swap its preview, export or delete. Icon grids, pause screens and fonts open an editor when clicked, and the **+** card at the end of each kind starts a new one from the vanilla textures. In those editors, **Export** beside a picture saves it as a PNG to paint over, the original if you haven't replaced it. Doors and backgrounds take an image file.

## Patches

Patches are whole builds stored as small `.xdelta` files. Import one someone shared, or **New Patch** makes one from a modded ISO you have. **Play** builds it and opens Slippi Dolphin. **Export ISO** saves it. To add your own skins on top of a patch, start a build from it; see [Building your game](05-install-tab.md).

![The Patches page](../img/04-patches-grid.png)

**Bundles** live here too. **Play** builds the game, sets up its HD textures, and launches Dolphin. Open a bundle to rename it, change its cover, or export the `.ssbm`.

## Sounds

Every character's page has **Sounds**. Make a sound pack, preview any of the character's sounds, replace one with your own audio file, and install the pack into a build.

![The sound pack browser](../img/04-sound-packs.png)

To change one skin for Unlocked, open the skin and choose **Sound pack**. Pick a Vault pack, a fighter `.ssm`, or a ZIP containing one `.ssm`. Search voices and effects by move, sound name or ID. Play **Vanilla** and **Pack** side by side. Use **Replace** or **Remove** to change the copy on the skin. Changes save immediately to that skin.

Install the skin or replace its slot in your project after each change, then use **Add Unlocked Game**. The attachment travels with the skin ZIP and Vault backup. Nucleus-built ISOs ignore it.

## Backing up

**Settings → Storage & backups → Vault Backup & Restore** saves the whole Vault as one zip. Restore with **Merge** or **Replace**.
