# First-Run Setup

First-run setup builds Nucleus's baseline data from a clean Melee ISO.

## What It Needs

Nucleus expects a vanilla Melee 1.02 ISO. That baseline is important because later workflows depend on known-good vanilla files for comparison, fallback assets, CSP generation, and restoration.

## How Nucleus Verifies The ISO

In the current setup flow, Nucleus tries auto-detect first and still allows manual browse as a fallback.

At a high level, the detection flow is:

1. Nucleus checks your saved Slippi Dolphin folder, then the default Slippi Launcher location.
2. if present, it reads `User/Config/Dolphin.ini` (macOS:
   `~/Library/Application Support/com.project-slippi.dolphin/netplay/User/Config/Dolphin.ini`)
3. it collects configured ISO locations from Dolphin's settings
4. it also checks nearby Slippi folders as a fallback
5. it looks for `.iso` and `.gcm` candidates and gives common vanilla-style names like `GALE01`, `vanilla`, and `Melee` higher priority
6. the backend hashes candidate files and compares them against the known vanilla Melee 1.02 MD5
7. setup only continues if the hash matches

If auto-detect misses, you can still browse to the ISO manually.

So the "is this really a vanilla 1.02 ISO?" check is hash-based, not filename-based.

## When The ISO Is Rejected

Setup, **Settings → Files & setup → Vanilla ISO** and the startup notice all say why a file was
refused, and the log records the same reason (`ISO rejected (<reason>)`):

- **Cannot read this file / folder** (`unreadable`): the operating system refused
  access. On macOS this is the privacy prompt for Downloads, Documents, Desktop,
  iCloud Drive or an external drive: once "Don't Allow" is clicked, macOS does
  not ask again. Allow SSBM Nucleus in **System Settings → Privacy & Security →
  Files and Folders** (or Full Disk Access), or move the ISO to a plain folder in
  your home folder such as `~/Melee`.
- **Compressed RVZ / WIA / GCZ / CISO image** (`compressed`): Dolphin and Slippi
  play these, but Nucleus needs the plain ISO. Dolphin's **Convert File...** (format
  ISO) restores RVZ, WIA and GCZ exactly; CISO cannot be restored to the original.
- **NKit image** (`nkit`): restore the full ISO with NKit's ConvertToISO.
- **Another game, region or revision** (`not_gamecube`, `wrong_game`,
  `wrong_version`): Nucleus needs NTSC Melee 1.02, disc ID `GALE01`.
- **Trimmed** (`trimmed`): the file is smaller than a full 1.02 disc.
- **Melee 1.02, but modified** (`modified`): the disc header and size are right
  but the MD5 is not. It is a modded build or a scrubbed dump. Slippi Launcher
  calls some scrubbed dumps valid; Nucleus needs the unmodified dump.

## What Setup Produces

The first-run process is not importing your mods. It is extracting and seeding the app's own reference data.

At a high level, setup prepares:

- vanilla character assets
- vanilla stage assets
- stock icons and stage icons
- AJ animation archives used by viewers and CSP generation
- the reference files the portrait renderer reads (`storage/test-base/files`)
- the files for built-in custom characters (Giga Bowser). Setup only *prepares*
  them — the slow part, rendering his portraits and recolors, happens the first
  time you click his greyed-out card in
  [Custom Characters](Custom-Characters.md), so it does not hold up setup.
- Watch Lite's 2D character animation geometry (downloaded once if this
  build didn't bundle it; until it exists the replay viewer falls back to
  "dot mode"). The backend also fetches it in the background on startup, so
  installs that finished setup before this feature existed pick it up
  automatically.

## Playing in Unlocked

On a new Windows, Linux, or supported Mac install, Nucleus opens in **Unlocked**. The switch under
the name in the top left (**Nucleus**, **Tracker**, **Unlocked**) changes modes.

Use **Volume** and **Music** beside the tabs at the top of the window. Changes apply while you play.
The bar also saves your choices for the next game you open. Turn **Music** back on to hear it at
its previous level. If you change either setting again in a project game, its later save carries
over when you close the game.

In **Unlocked → Games**, click **Install** on the **Nucleus Unlocked** card to install the game client.
You need your own Melee 1.02 disc image. On Mac, Unlocked appears when you run the Apple silicon
version of SSBM Nucleus natively on macOS 15 or later.
Windows and Linux need a processor with AVX2. Linux also needs 64-bit x86 and OpenGL 4.5.
Installing or updating keeps your saves, settings, and Melee disc. Updates move packs from the old
version's `TexturePacks` folder and keep their switches. If the old version is still on disk,
Unlocked can recover missing packs when the app starts with the game closed. Packs that cannot be
moved stay in the older version. The move is limited to `TexturePacks`. Custom music, borders,
menu backgrounds, and shaders are outside its scope.
Choose the **Vanilla** card to play Melee with nothing changed.

This release leaves custom fighters out of **Nucleus Unlocked**. You can still edit them in
**Character Creator**, share them as ZIPs, and use them in projects and ISO builds.

The Linux client release determines its minimum glibc version (currently 2.38, which Ubuntu 24.04 meets).
**Games** shows the requirement above the cards if your PC cannot run the client. Games with a Dolphin
target can still run there. **Report a problem or idea** shows how the last game session ended.
If **Open data folder** fails, the **Games** page shows the folder path so you can open it yourself.

Under **Unlocked → Games**, a project exported with **Add Unlocked Game** has its own card.
**Add a game** at the end of the page opens the project you pick on its Export screen, or creates a new one.
**⋯ → Edit mods** on a card opens its project on the Install page. Export the project again to put the changes
in the same card. If Nucleus can't find the project, it asks for its `.mexproj` file.
Older cards made from a modded ISO, Vault patch or bundle are hidden and their files stay on disk.
You can still open patches and bundles in Slippi Dolphin with **Play** in the Vault.
It starts on the clean disc with its own **Mods** catalog and uses the same client update check
and Slippi account selection as your other added games. Expand **Changed** for costume color changes and **Left out** to see each omitted mod
and its reason.

Start **Nucleus Unlocked** from the app, then open **Mods → Manage → Characters** in the game.
Open an installed skin and press **Z** for **Retake portrait**. Choose a saved pose with the D-pad
and **A**. Paired Ice Climbers use the default pose. Press **B** to leave and cancel a pending
retake. The new portrait appears in Manage and on character select and stays after a restart.
Keep SSBM Nucleus open while you retake it.

For the desktop pose editor, close the game and open **⋯ → Installed skins** on the
**Nucleus Unlocked** or project game card. Skins that were loaded directly from a disc are hidden.
Click **Retake portrait** beside a skin, then use **Retake CSP** or pick a pose with **Pose**.
Choose **Use it** to save the preview for the next time you play that game.

When you start a game, the card briefly shows **Checking for updates…**. If a newer version is
required, click **Update**, then click **Play** when it finishes. If the update fails or you cancel
it, the card tells you what happened and offers **Play** to check again. If the server is unreachable,
you can start the version you already have. When a card already shows **Update**, use **⋯ → Check and play**
to check again. To check without launching a game, open **⋯ → Check for updates** on the **Nucleus Unlocked**
card. If the check still finds the update, **Update** comes back and the message stays visible until you retry.
**Client details** in the same menu shows when the client was installed, its CPU requirement, and
whether Tracker can use it to watch replays. If an update finishes while a game is running, the card shows
that it is ready for the next game.
In **Tracker → Replays**, the replay's **▶ MU** button also shows **Checking for updates…**
and stays disabled while its start is being checked.

Unlocked does not need the first-time setup above. It only needs to know where your Melee ISO is.
The first time the page opens it looks for the ISO in the folder your Slippi Dolphin uses. On a PC
that cannot run the client, Games searches only if a game on the shelf can play in Dolphin. If the
card shows **Choose ISO**, click it and pick the file. The file is checked the same way as in
Settings. Change it later in **Settings → Files & setup → Vanilla ISO**.

Nucleus also supplies Sheik's five character-select portraits from its vanilla assets whenever
you start Unlocked, including before first-time setup by using the portraits bundled with the app.
Missing or outdated copies are refreshed automatically. If the source portraits are unavailable,
the game still starts.

## Finding Settings

Select **Settings** in the header from any mode. Settings opens on **Nucleus**,
**Tracker**, or **Unlocked**, based on where you opened it. Pick any shared section
or mode tab from the left. On narrow windows, the categories sit above the cards.

**General** includes sound, updates, community, bug reports, and credits.
**Files & setup** holds the Melee ISO and Slippi Dolphin paths used in setup, projects and Unlocked.
Missing paths stay visible after an upgrade. Choose **Find ISO** or **Find Slippi Dolphin** to check
another path saved before the upgrade and look in Slippi's usual locations, or use **Browse** to choose
a replacement. **Files & setup** also has **Run Setup Again**. **Account** holds the Upload sign-in
(an ssbmnucleus.net account or Discord, either one), Patreon, and the start.gg tournament profile.
**Storage & backups** holds data location and Vault backup and restore.

**Nucleus → Tools & Vault** has export tools, texture packs and Vault controls. **Nucleus → AI** has
the MCP connection, model import tools and creation toolkit in builds with Randall. **Tracker** has
replay folders, the Cloud library and phone pairing.

### Unlocked game settings

Select **Game settings** in **Settings → Unlocked** or on the **Games** page to open the game's own
settings window. The button says **Settings window open** while it is open. If the window fails to start,
the reason appears below the shortcut until you try again. **Settings → Unlocked** also shows the current
client version and any update ready for the next game.

The settings window uses the same Unlocked profile as the built-in game. Unlocked refreshes a
copy of your Slippi account before launch and leaves the Slippi account folder untouched.
On Windows, the **Slippi** account menu under **Your games** lists sign-ins from both the stable
Slippi build and Mainline Beta when both have a saved sign-in.

Use the Unlocked top bar to adjust **Volume** and mute or unmute **Music** at its saved level.

## Keeping Nucleus Up To Date

Nucleus checks for updates about 15 seconds after opening, then every six hours.
If a check fails, it retries after five minutes. Returning to the app or waking
your computer also checks when one is due. You can always use **Settings →
General → Check for Updates** to check immediately.

A newer public release shows a banner and a dot on Settings. Dismissing a banner
hides it for that version; the next release can show it again. A private preview
newer than the public release will not show an update until a newer release is
available.

## Why It Matters Later

A lot of later features silently rely on setup having happened already:

- missing stocks can fall back to vanilla assets
- CSP generation has the vanilla data it needs
- pose thumbnails can be rendered against vanilla costume and animation files
- stage and UI previews have a stable source of baseline assets
