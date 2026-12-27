# 2. The basics

Use the switch under the name in the top left to go between **Nucleus**, **Tracker**, and **Unlocked**.

## Unlocked

Unlocked is available on Windows, Linux, and Apple silicon Macs running macOS 15 or later. On Mac,
open the Apple silicon version of SSBM Nucleus natively. Click
**Install** on its **Nucleus Unlocked** card to install the game client. You need your own Melee 1.02
disc image. Windows and Linux also require AVX2. Linux needs 64-bit x86 and OpenGL 4.5, and the
offered Linux release determines the minimum glibc version
(currently 2.38, which Ubuntu 24.04 meets). **Games** shows the requirement above the cards if your
PC cannot run the client. Games with a Dolphin target can still run there. On a PC that cannot run
the client, Games looks for your disc only if a game on the shelf can play in Dolphin. If the app
cannot find your Melee ISO, click **Choose ISO** on the card and pick the file.
The **Vanilla** card starts Melee with nothing changed.

This release leaves custom fighters out of **Nucleus Unlocked**. You can still edit them in
**Character Creator**, share them as ZIPs, and use them in projects and ISO builds.

Unlocked refreshes its own copy of your Slippi account when it starts. Game Settings uses the
same Unlocked profile, and your Slippi account folder stays untouched.
On Windows, open the **Slippi** account menu under **Your games** to choose a sign-in from either
the stable Slippi build or Mainline Beta.

Use **Volume** and **Music** beside **Games** and **Settings** at the top of the window. You can
adjust the overall volume or mute music while you play. Turning **Music** back on restores its
previous level. The bar saves your choices for the game you're starting or playing and for the
next game you open. If you change either setting again in a project game, its later save carries
over when you close the game.

A project you export with **Add Unlocked Game** has its own card under **Unlocked → Games**.
Click **Play** to start it and use the game's **Mods** menu to switch its installed skins.

To add one, click **Add a game** at the end of the page. Pick a project and it opens on
[Export](06-export.md), where you click **Add Unlocked Game**. If you create a new project instead, it opens on
its Install page so you can put mods in it first.

To change what is in a game, open **⋯ → Edit mods** on its card. Its project opens on the Install page. When you are
done, [export it](06-export.md) again and the same card gets the new mods. If Nucleus can't find the project, it asks
for its `.mexproj` file. A game whose project you deleted still plays, but its mods can't be edited.

**Left out** on the card shows omissions and **Changed** shows costume color differences.
Old cards made from a modded ISO, Vault patch or bundle no longer appear in Games. Their files
stay on disk. For patches and bundles, **Play** in the Vault still opens Slippi Dolphin.

When you start Nucleus Unlocked from the app, open **Mods → Manage → Characters** in the game.
Open an installed skin, press **Z** for **Retake portrait**, and choose one of that fighter's
saved poses with the D-pad and **A**. Paired Ice Climbers use the default pose. Press **B** to
leave and cancel a pending retake. The new portrait appears in Manage and on character select
during the same session and stays after a restart. Keep SSBM Nucleus open while you retake it.

To retake a portrait from the desktop, close the game and open **⋯ → Installed skins** on
the **Nucleus Unlocked** or project game card. Skins that were loaded directly from a disc
are no longer listed. Choose **Retake portrait** next to a skin. Use
**Retake CSP** to render its current pose, or **Pose** to choose a saved pose or make one
with that model. Choose **Use it** when you like the preview. The skin shows the new portrait
on character select the next time you start that game.

When you start a game, the card briefly shows **Checking for updates…**. If a newer game client is
available, click **Update**, then click **Play** when it finishes. If the update fails or you cancel
it, the card shows what happened and offers **Play** to check again. If the server is unreachable,
you can start the version you already have. When a card already shows **Update**, use **⋯ → Check and play**
to check again. In **Tracker → Replays**, the replay's **▶ MU** button also shows **Checking for updates…**
and stays disabled while its start is being checked.

Updates move packs from the old version's `TexturePacks` folder and keep their switches. To see them,
select **Game settings** on the **Games** page, then open **Video → HUD and texture packs**. If a pack
cannot be moved, it stays in the old version. This update behavior is limited to `TexturePacks`.
Custom music, borders, menu backgrounds, and shaders are outside its scope.

### Send a crash report

**Open data folder** at the top of **Games** opens the folder with your game logs and saves. If the
file manager fails to open it, the app shows the path so you can open it yourself.

If a game crashes, its card shows the error the game recorded, or tells you when the log has no error line.
Common Windows exit codes are shown in words, such as **access violation**. Click **Send crash report**
on the card to review the available game logs and crash text before sending the report.

### Report a problem or idea

Click **Report a problem or idea** at the top of **Games**. The form defaults to the last game you played. Pick a different game in the form.

Choose **Problem** or **Idea**, then write a note. You can leave a Discord handle or email for follow-up. A problem includes the game's available log, console output, crash report text and session details. Close a running game before including its session. If there is no recorded session, it sends the newest part of Nucleus's own log instead. An idea sends the note and report details by default. Select **Include my last game's log** to add logs.

The report shows whether the last game closed, crashed, or stopped with an error. Check the files and sizes under **What is sent**. **Send Report** uploads the saved preview. If the preview expires after 15 minutes, review the fresh preview before sending. Tokens and personal file paths are removed from the note. Game files are also scrubbed for Slippi names and connect codes. The Unlocked crash dump stays on your computer.

![The Unlocked Games page and its problem report form](../img/02-unlocked-report.png)

## Nucleus

In Nucleus mode, the tabs across the top are **Upload**, **Vault**, **Install**, and **Settings**.

![The tabs across the top](../img/02-tabs.png)

**Upload** unlocks when you sign in with a website account. Pick the skins, write a description, add screenshots, and post them to [ssbmnucleus.net](https://ssbmnucleus.net); the post gets an **Add to Nucleus** button so anyone can send it straight into their app.

You can also add a zip or a DAT from your computer. Upload reads it the way the website's own upload page does: each costume inside gets its own card on the post, with its portrait and stock icon when the zip has them, and a stage gets a card with your cover screenshot. Zips inside your zip are opened too. Those cards are what the game's **Mods > Characters** list and search find. The post's download holds your zip exactly as you added it. A zip with no costume or stage in it is still posted, as a plain download with no cards.

![The Upload tab](../img/02-upload.png)

Open **AI → Retexture a costume** to recolor a stock or Vault costume with Randall. For example, pick
Jigglypuff's blue costume from the stock roster and ask Randall to make the bow purple.

## Vault versus build

- The **Vault** is your mod library. Everything you import lands here.
- A **build** (the app also calls it a project) is a game you are putting together from Vault mods. You can export it as an ISO or add it to Unlocked.

Nothing in the Vault is in your game until you install it into a build, and removing it from a build never deletes it from the Vault. Several builds can share one Vault.

So the whole flow is: [get mods](03-getting-mods.md) into the Vault, [put them in a build](05-install-tab.md), [export](06-export.md).

## Import

The round **Import** button in the bottom right of the Vault, or drop files anywhere on the window. Nucleus works out what each file is.

![The Import button](../img/02-import-fab.png)
