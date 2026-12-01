# 2. The basics

Use the switch under the name in the top left to go between **Nucleus**, **Tracker**, and **Unlocked**.

## Unlocked

Unlocked is available on Windows and Linux. Click **Install** on its **Nucleus Unlocked** card to install
the game client from the app. You need your own Melee 1.02 disc image and a processor with AVX2. Linux
also needs 64-bit x86 and OpenGL 4.5. The offered release determines the minimum glibc version
(currently 2.38, which Ubuntu 24.04 meets). **Games** shows the requirement above the cards if your
PC cannot run the client. Games with a Dolphin target can still run there. On a PC that cannot run
the client, Games looks for your disc only if a game on the shelf can play in Dolphin. If the app
cannot find your Melee ISO, click **Choose ISO** on the card and pick the file.
The **Vanilla** card starts Melee with nothing changed.

Use **Volume** and **Music** beside **Games** and **Settings** at the top of the window. You can
adjust the overall volume or mute music while you play. Turning **Music** back on restores its
previous level. The bar saves your choices for the game you're starting or playing and for the
next game you open. If you change either setting again in a project game, its later save carries
over when you close the game.

A project you export with **Add Unlocked Game** has its own card under **Unlocked → Games**.
Click **Play** to start it and use the game's **Mods** menu to switch its installed skins. Open
**Left out** shows omissions and **Changed** shows costume color differences on the card.

When you start a game, the card briefly shows **Checking for updates…**. If a newer game client is
available, click **Update**, then click **Play** when it finishes. If the update fails or you cancel
it, the card shows what happened and offers **Play** to check again. If the server is unreachable,
you can start the version you already have. When a card already shows **Update**, use **⋯ → Check and play**
to check again. In **Tracker → Replays**, the replay's **▶ MU** button also shows **Checking for updates…**
and stays disabled while its start is being checked.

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

## Vault versus build

- The **Vault** is your mod library. Everything you import lands here.
- A **build** (the app also calls it a project) is a game you are putting together from Vault mods. You can export it as an ISO or add it to Unlocked.

Nothing in the Vault is in your game until you install it into a build, and removing it from a build never deletes it from the Vault. Several builds can share one Vault.

So the whole flow is: [get mods](03-getting-mods.md) into the Vault, [put them in a build](05-install-tab.md), [export](06-export.md).

## Import

The round **Import** button in the bottom right of the Vault, or drop files anywhere on the window. Nucleus works out what each file is.

![The Import button](../img/02-import-fab.png)
