# Changelog

All notable changes to SSBM Nucleus are documented here.

## 0.12.0 — 2026-12-26

- **Games** installs or updates **Nucleus Unlocked** to client 0.3.0: Training Mode while connected to someone, a CRT look, and many more effect files.
- **Add to Nucleus** works when Nucleus is closed. The link opened the app, but its question vanished as the app finished loading, and later links did nothing until a restart.
- **Unlocked → Games:** **⋯ → Edit mods** on a project's card opens that project on its Install page. Export it again to put the changes in the game. It also works for cards you already have, and if the project was moved Nucleus finds it or asks for it.
- **Unlocked → Games** ends with **Add a game**. Pick one of your projects and it opens on Export, ready for **Add Unlocked Game**, or create a new one there.
- Exporting a project to **Unlocked** again keeps the game's name and description. They used to go back to the project's folder name and blank.
- Problem reports no longer show where on your computer the projects behind your Unlocked games are.
- **Tracker** reads compressed `.slpz` replays everywhere it reads `.slp`: the replay list, stats, combos, Watch, Watch Lite, **Combo Video** and Cloud uploads. Nothing is written to your replay folder. A game kept as both `.slp` and `.slpz` counts once.
- **Tracker → Replays** hides games with a CPU or only one player. Turn on **Show CPU and practice games** to see them. Combos and the **Combo Video** pickers follow the same switch, and these games no longer upload to the cloud. A game you share yourself still uploads.
- **Tracker → Replays:** click your character in an **Offline** row to mark which player you were. The game then shows a win or loss, and Nucleus offers to mark your other offline games with that character, with Undo.
- **Tracker → Combos** sorts by **Best**: the combos you would put in a combo video first, each with a short reason. Kills count most, then many different moves. Throw chains and two-hit combos rank low. Randall uses the same ranking when you ask for your best combos.
- **Tracker → Stats** has **Online**, **Offline** and **All** once you have offline games. It opens on Online, so your numbers do not change. Ask Randall to mark many offline games at once.
- **Tracker → AI** counts the offline games you marked as yours. Rivals, scouting, sets and Slippi rank stay online only.
- Importing a character model in **Randall** now checks the finished costume beside the original and fixes what looks wrong before saving it. If the fixes are not better, you get the first version. Tell Randall what still looks off and it corrects that part.
- Model imports choose better fighters when you do not name one, and always offer the nearest few. Tails swing, mouths and hands are no longer left out, and blinking no longer covers the whole face.
- **Your own AI** can finish a model import by eye over MCP: look at it beside the original, change a part, and rebuild (`port_guide`, `port_look`, `port_change`, `port_build`).
- **Vault → Extras** imports 246 of the 268 effect files on the website, up from 160, including ones that replace a model such as guns, beams and Shines. Removing one restores the original. The rest say why they cannot be installed.
- **Vault → Edit model** can take a single part from another skin, such as one glove, without every other part that shares its texture. Check **Edit all parts with this texture** to change them together. Swapped eyes keep their own blink.
- When Nucleus is slow to start, it now offers **Keep waiting** or **Retry** and no longer gives up after a minute. If it cannot start, it says why and what to try.
- **Export** now sits beside every picture you can replace, so you can use the original as a base. It is new on the **Ready / Go / Game** words, percent digits, pause screen, character select icons, every portrait, custom fighter and stage icons and banners, franchise icons, shield and shine pictures, bundle and patch images, the disc banner and Unlocked game covers.
- Updated Electron and other parts for security fixes.

## 0.11.1 — 2026-12-18

- **Games** installs or updates **Nucleus Unlocked** to client 0.2.1.
- **Tracker** and **Combo Video** list offline replays, including Wii and Unlocked offline matches, as **Offline**. They do not change your player stats.
- Changing a custom character's emblem icon keeps the icon and the results-screen model together, which fixes a crash after import or install.
- **Tracker** stats count a stock taken within a situation's three seconds as a gain, and count rollback replays once per frame.
- **Watch Lite**, phones and share links work out punishes from the replay itself.
- **Cloud Vault** no longer uploads every punish file again after a detector fix.

## 0.11.0 — 2026-12-13

- **Tracker → Combo Video** edits clips from Slippi replays on a timeline. Trim by frame, add music or fades, save the project, and export with Watch Lite or Slippi playback Dolphin.
- **Nucleus Unlocked** now runs on Apple silicon Macs with macOS 15 or later. Open **Games** to install or update to client 0.2.0 on Windows, Linux or Mac.
- **Tracker → AI** lets you ask Randall about your replays. Link Patreon and ask a question like “How often do I win after losing the first stock?”

- **Vault → Edit Textures** now lets you **Save over this skin** with one backup and **Undo last save**. It keeps the name, slot, order and sound pack. **Save as new skin** remains the default.

- **Vault → Characters → Custom Characters** now has a pencil for editing moves in Character Creator. Review damage, angle, knockback, size and offset changes, save with one automatic backup and Undo, or keep a separate copy. Share the fighter, portraits and stock icons in one ZIP, or use the fighter in projects and ISO builds.
- **Vault → Characters** now has **Edit model** beside **Edit Textures**. Click a part on the model or in the list to hide, move, scale or swap it with a matching part from another skin of the same fighter. **Save as new skin** makes a copy with its own portrait and stock icon. Saving requires Blender from **Settings → Nucleus → AI → Model import tools**.
- Exporting a project to **Nucleus Unlocked** leaves custom fighters out for now. **Add Unlocked Game** shows how many it skipped.
- **Vault → Sound pack** lets one skin carry its own voice and effects into Add Unlocked Game, skin ZIPs and Vault backups. Nucleus-built ISOs ignore the attachment.

- **Tracker** no longer retries replays its frame reader cannot read. Replays saved by Slippi 3.0 to 3.6 (mid-2020) are skipped up front, and any other replay the reader gives up on is tried once, then again only when the file or the reader changes. They stay in your replay list and in Combos; frame-based features (Watch Lite, deep stats, vault frames) skip them as before.
- **Tracker → Combo Video** can record in-between frames for slow clips with **Real slow motion (Nucleus Unlocked)**. The per-clip option needs a recording-capable Windows client, the game camera, and a vanilla look. If recording falls back to Dolphin, the clip shows why.
- **Add Unlocked Game** keeps retail costume replacements in their original color slots and skips removed colors on character select. Zelda and Sheik share the same removed colors. Online opponents see the retail costume for the chosen slot.

- **Tracker → Combos** uses the defender's recovery to group follow-ups. Shield stun and throws can keep a sequence together, and a return to control or a counterattack can end it sooner. Use **Analyze now** to update older results.
- **Tracker → Combos** opens with no damage minimum, so a short combo that takes a stock is listed. The four-move minimum stays.
- In-game tests and previews (costume and stage checks, playable preview) no longer save a Slippi replay into your replay folder.
- Updated the desktop runtime and WebSocket dependencies for security fixes.

- **Tracker → Combos:** a long combo's moves no longer stop at the opponent's name. The list scrolls sideways inside its row with the mouse wheel, a drag, or a trackpad swipe, and a fade marks the side with more moves. Short combos look as before.
- **Tracker → Replays → ▶ Watch** has a seek bar under the game. It shows the time played and the game's length. Click or drag it to jump, and Dolphin fast-forwards there. It appears when you watch one whole game without recording it.
- **Tracker → Replays → ▶ MU** opens a start page with a playback speed choice on supported Nucleus Unlocked clients. Tracker remembers the last speed you picked.
- **Unlocked → Games** now shows the built-in games and exported projects. Old disc cards and skins loaded directly from a disc disappear from their lists. Their files stay on disk. You can still play patches and bundles in Slippi Dolphin from the Vault.
- Vault backups keep saved Combo Video projects and songs. Clip render history and previous render errors start fresh after a replacement restore.
- Combo Video can reject a damaged replay through Tracker's replay guard before reading fighter positions.
- **Unlocked** updates move packs from the old `TexturePacks` folder and keep their switches. The app can also recover missing packs from older installs still on disk.
- The Slippi account menu in **Unlocked → Games** now finds Windows sign-ins from Slippi's Mainline Beta.
- **Tracker → Lucky Stats → Events** finds nearby Melee tournaments on start.gg. Save your location, browse upcoming or recent events, and open singles or doubles brackets without linking an account.
- **Tracker → Lucky Stats** now includes your start.gg placements, runs and replay links under **Me**. Open a tournament in **Events** to see its bracket and any matching Lucky Stats standings. Start.gg results and replays work without a Lucky Stats key.
- **Tracker → Lucky Stats** shows player pictures in search, Compare, and standings. Open Fantasy contests link directly to the draft on Lucky Stats.
- **Tracker → Lucky Stats → Region** opens your player's standings and highlights your row. Use **Show 50** to load more players, **View another region** to browse, and **Back to my region** to return.
- **Use this folder** can reopen your library when Nucleus reports an identity mismatch at startup. Review the path, last-used date, Vault skin count, and project count before confirming. Nucleus keeps any scheduled move and refuses unfinished copies.
- **Combo Video:** a clip's real render can use its own camera: a fixed framing of the game's camera (closer, around the action, higher, or to the side) or a move from one framing to another across the clip.
- **Combo Video:** a clip's camera can be a **Path**: place keyframes along the clip (scrub, **Add keyframe**, set the camera) and the camera flies a smooth curve through all of them. Keyframes show on the clip and can be selected, dragged to another moment, changed or deleted. The preview plays the path and the real render uses the same one. Your own AI can set a path over MCP.
- **Combo Video:** your own AI can now aim a **Path** camera well over MCP: it reads where the fighters and the stage are, can ask a keyframe to frame both fighters (or one) instead of giving numbers, can make the camera follow a fighter, gets a warning when a fighter leaves the picture or hides under the HUD, and can look at a quick wireframe preview without Dolphin. Hits now name their move and a kill its blast zone. The editor keeps such keyframes and shows the camera they give.
- **Combo Video:** real renders of clips late in a game start on the frame you chose. They could start up to 7 frames late (about one frame per 18 seconds into the game). Clips already rendered record again once.
- **Combo Video:** **Render this clip** and **Render for real** no longer fail with "Dolphin dump is missing frames" when Dolphin runs faster than the screen refreshes, and they record silently. A clip whose render failed stays marked **Failed** with the reason, also after a reload, until it renders or you dismiss it.
- **AI:** a retexture where Randall repeated the same step no longer leaves the whole window blank (blue), and the AI tab no longer stays blank on such a chat afterwards. A chat saved damaged opens with a note at the top; a step that cannot be shown says so in its place, and if the whole chat cannot be shown the tab offers a new chat, deleting it, or opening another.
- **Retexture a costume** recognizes Jigglypuff's stock bow, headband, flower and crown as parts you can recolor on their own.
- **Combo Video:** **Add combo** opens the combo search in a dialog with a light preview of each result, so the editor keeps a larger preview. **Render this clip** records one clip in Dolphin and keeps the real footage with the project. **Render for real** reuses those clips. Vault skins and stage skins can be set for the project and for each clip.
- **Adding characters or stages to a project:** when it fails, the message now gives the real reason (for example a full effect table). It used to show one note per character without a Classic, Adventure or All-Star ending image, which read as if those images were missing and blocked the add. They never were: the build uses another character's image for them.
- **Your own AI:** fighter ports in the creation toolkit no longer stop at "the app has no vanilla Melee disc recorded". Nucleus now tells the toolkit where your vanilla disc is the first time it runs it. The `native_port` tool also says that Brawl and Ultimate fighters are read by `port` from the extracted disc, with no `read_source` step.
- **Combo Video:** each clip has a **Speed** from 0.25× to 2× (slow motion repeats frames; a freeze on the last hit is never slowed), and can **End N frames after the last hit** (34 by default), one clip or **Apply to all clips**. **Impact effects** (Off, Subtle or Strong, for the project or one clip) add a zoom punch, a flash and a shake on a clip's biggest hits. **Sync hits to the beat** finds a song's beats when it is added and nudges each clip's speed between its hits so they land on beats. Speed and effects need no new Dolphin recording. Your own AI can do all of this over MCP and read each clip's hits and the song's beats.

## 0.10.1 — 2026-11-30

- Removed **Your own client folder** from **Settings > Unlocked**. Games launched with Nucleus Unlocked always use the installed client.
- **Settings** opens from the header in every mode. Shared controls sit alongside dedicated Nucleus, Tracker, and Unlocked tabs.
- **Run Setup Again** is in **Settings → Files & setup**, and the start.gg **Tournament profile** is in **Settings → Account**.
- The Melee ISO and Slippi Dolphin paths stay in sync across Settings, setup, projects, and Unlocked. **Find ISO** is available when a saved disc moves. Account and Cloud update together after Patreon changes.
- A problem report from Unlocked with no recorded game session sends only the newest part of Nucleus's own log, not every app log.
- **Settings → Account** has one sign-in for Upload: your ssbmnucleus.net account or Discord, with an **or** between them. Once you are signed in, only the account you used is shown. **Link Patreon** is an outlined button on the right of its card, beside **View tiers**.
- **Settings → General → Bug Report** says it is for the app, and points game problems to **Report a problem or idea** in Unlocked.
- Upgrading keeps saved Melee ISO and Slippi Dolphin paths, including missing locations you can repair with **Find** or **Browse**. Vault backups leave both settings on this computer.
- Installing a Vault costume that has no portrait no longer leaves its slot without one, which showed Mario's portrait on the character select screen. This covers **Replace**, **Add** (one or many), Randall's installs and custom-character skins. The slot gets a render of the costume, or its own vanilla portrait if the render fails or takes longer than a minute (Mr. Game & Watch in the colour the slot plays in). The render is saved to the Vault costume, so its card shows a portrait and the next install doesn't render again; a costume that already has a portrait is never changed. While the portrait is made, Replace says so. The Sheik or Zelda slot added beside a lone Zelda or Sheik now carries its vanilla portrait too, and an export warns about any slot still left without one.
- The Install page no longer shows the previous fighter's costumes when a Replace finishes after you have moved to another fighter.
- **Upload**: a zip or DAT added from your computer now gets the same costume and stage cards the website's upload page makes (zips inside it are opened too), so the game's **Mods > Characters** list and search find it. Its download still holds the zip exactly as added.
- Linux and macOS: playing or building an xdelta patch no longer fails with **Permission denied**. 0.10.0 packed its bundled xdelta3 so it could not run. The error card's close mark also shows correctly.

### Tracker

- **Settings → Tracker → Replays** lets you add folders for Tracker to scan. Missing folders keep their indexed games.
- When removing a replay folder, choose whether to keep its games in Tracker or forget their local history.
- Nucleus Unlocked saves replays to the Slippi Launcher folder. Its own folder is only listed when there is no Slippi folder or it already holds replays, so it no longer shows as **Missing**.
- A replay folder chosen in Nucleus Unlocked's own settings (**Game → Replays**) is listed and scanned as **Nucleus Unlocked (chosen folder)**, month folders included, also when the game was started outside Nucleus. A chosen folder on an unplugged drive is left out quietly until the drive is back.
- **Settings → Tracker → Cloud** shows the phone setup steps once, beside **Pair your phone**. The second copy behind **Mobile setup guide** in the Cloud library card is gone.

### Vault

- ISO scans match disc portraits to their costumes and keep skins without a portrait selectable. Each Ice Climbers pair counts as one skin. A modded English Red Falcon is found too.
- **Export skins** is available above the Vault’s **Characters** grid and in **Settings → Nucleus → Tools & Vault**. It uses the bulk portrait retake chooser to save selected skins for regular fighters to one ZIP, with a progress count and cancellation until the final save starts.
- The Back button, name, and toolbar stay visible while scrolling through a character's skins or a stage's variants.
- **Show in Folder** in the skin editor selects that skin’s ZIP in your system file manager.
- Replace Peach's neutral-special Toad and Young Link's taunt milk bottle from their **Extras**.
  Each replacement applies to every costume color for that fighter. On the website, use
  **Add to Nucleus** on an effect tagged **Toad** or **Taunt** to save it to the matching Extra.
- Toad and Taunt replacements imported from a fighter DAT keep their in-game materials,
  including the milk bottle's glass.
- Model Extras can import a COLLADA model together with its textures, as loose files or a ZIP.
  The import dialog lists missing textures, and the Vault keeps supplied textures with the model.
- Young Link's **Taunt** and **Sword Trail** can be installed in either order. **Toad** and **Taunt**
  check joint compatibility. Fox and Falco gun models can be saved before opening a project.
- **Add to Nucleus** shows why a website download was refused. An untagged Fox or Falco fighter
  file can import both its laser and Side-B colors together. The gun model is a separate choice.

### Unlocked

- The account line under **Your games** is a menu of your Slippi accounts: Nucleus remembers each one it has seen, and you choose which one games sign in with. **Add an account…** says how to add another. Switching is off while a game runs, and forgetting an account never touches the Slippi Launcher's files.
- The header shows Nucleus, Tracker and Unlocked as a small switch under the name; click a mode to go straight to it. Clicking the name still goes to the next mode.
- A crashed game's card has a **Send crash report** button. It shows what will be sent and sends nothing until you press **Send**.
- When a game can't start because of a setup step, its button does that step (**Install**, **Choose ISO**, **Set up Dolphin** or **Open settings**) instead of showing a disabled **Play**.
- Unlocked finds your Melee ISO by itself where first-time setup would look, or lets you choose it, without running first-time setup.
- Removed the shortcut in **Install → Export** that built an ISO and put it on the Unlocked shelf. Previously added discs remain playable under **Unlocked → Games**.
- **Game settings** opens the game's own window from **Settings → Unlocked** and from **Games**. Both shortcuts show the reason if the window fails to start.
- **Settings → Unlocked** shows the selected client's version and when an update will be used. Install, update, or check for an update from the **Nucleus Unlocked** card in **Games**.
- Top-bar audio edits preserve concurrent game saves and newer changes to shared audio. The top bar warns if closing a project game may restore an earlier value.
- Sheik's character-select portraits refresh on every game launch, including before first-time setup.
- On Linux, Unlocked checks the computer and glibc before downloading the client and keeps the game's exit status when it restarts itself.
- Games shows the Linux client requirement while keeping Dolphin playable. On an incompatible computer, automatic disc discovery runs only if a game on the shelf can play in Dolphin.
- If **Open data folder** fails, Games shows the path so you can open it yourself.
- **Report a problem or idea** shows how the last game ended. The report ZIP records the same outcome and message when the crash file is missing.
- When a game crashes, its card and crash report show the error or exit code, with common Windows codes named in words.
- Adjust game **Volume** and toggle **Music** in the Unlocked top bar. Changes apply to the current
  game and carry over to the next one. Closing a project game can recover an audio change if the
  bar could only save it to that game. Later audio changes saved in the game also carry over.
- **Install → Export → Add Unlocked Game** puts a project on its own Games card with supported
  project mods preinstalled from the files you installed. The result and card show omissions and
  costume color changes. Export again to update the same card, even after renaming the project.
  A failed or canceled re-export keeps the old game.
- You can cancel an Unlocked project export until the final shelf save starts.
- Canceling an Unlocked project export, or one that runs out of time, now says so instead of
  reporting that the project's files could not be read.
- Project exports keep Pokémon Stadium skins with their transformations and can carry custom fighter
  sounds. The export reports unsupported project changes, and project games merge their saved
  preferences into the shelf's shared settings.
- Exported stage skins show their Nucleus screenshots in **Mods → Manage**, including the base
  skin's screenshot for a Pokémon Stadium set.
- **Left out** includes unsupported changes to project records. A client startup failure during
  export preserves the existing card, and each card keeps its own Mods choices.
- Project exports recognize default team colors and menu graphics generated by m-ex. Installed
  menu edits still appear in **Left out**, and Captain Falcon's red costume is found in either language.
- Open **Report a problem or idea** or **Open data folder** from the top of **Games**. The data folder
  holds one folder per game. The Unlocked form
  lists the files and sizes, then sends the preview you reviewed. Problems include the latest
  game session when available. Ideas let you choose whether to include it.
- On Windows and Linux, **Play** checks for a newer game client. If an update is available, the card
  shows **Update** so everyone online can use the same version. Offline play still works.
- The Games card shows when it is checking. After a failed or canceled update it shows the reason
  and lets you try **Play** again. **Check for updates** brings back **Update** when the version is
  still available, and the reason stays visible until you retry.
- **Client details** keeps launch errors visible on the game card. On narrow windows, the Unlocked
  header wraps to leave space for the window buttons.
- Slow update connections close when their deadline expires or you cancel. The Games card shows the
  latest failure, and Tracker's **▶ MU** replay button shows **Checking for updates…** while it waits.

### Unlocked on Linux

- **SSBM Nucleus Unlocked** now installs, updates, and starts on Linux the same way it does on
  Windows. Open its card to install the game client. You need your own Melee 1.02 disc image, a
  processor with AVX2, a graphics driver with OpenGL 4.5, and Ubuntu 24.04 or another distribution of
  the same age or newer. The first Linux client is 0.1.2 and requires SSBM Nucleus 0.10.1 or later.
- Unlocked is the first mode you see on a new Linux install, as on Windows. Your Slippi account and
  replay folder are picked up from Slippi Launcher when it is set up on the same computer.
- Added games whose fighters bring their own code cannot start in Unlocked on Linux yet. They still
  play in Dolphin.
- Unlocked is not available on macOS.

### AI

- Settings > Nucleus > AI now includes copyable OpenCode setup for connecting it to Randall's tools.

## 0.10.0 — 2026-11-25

### Unlocked on Windows

- **SSBM Nucleus Unlocked** is a native Melee client based on Melee Unlocked by Hero88go.
  Nucleus installs it the first time you use its card and keeps it up to date. You need your own
  Melee 1.02 disc image and a processor with AVX2. The first client release is 0.1.0 and requires
  SSBM Nucleus 0.10.0 or later.
- The in-game mod manager lets you equip character and stage skins. In online games, opponents
  see each other's skins. The game downloads them from ssbmnucleus.net and checks them before use.
  Fighters, New Stages, Particles, and Menus are listed as coming soon.
- Play Slippi ranked, unranked, and Direct, or join a doubles lobby. Direct has an **Items**
  option that works when both players turn it on. Training Mode is built in.
- The **Vanilla** card starts Melee with nothing changed. Unlocked is the first mode you see on a
  new Windows install. Click the wordmark to switch modes.

### Tracker

- Tracker shows player names and connect codes from the start of an online game when the replay
  metadata has none. It checks previously indexed games with missing names once.

## 0.9.2 — 2026-11-23

### Fixes

- The model import tools download no longer stops with "certificate has expired" on PCs that
  have an old Let's Encrypt certificate saved. download.blender.org moved to a new certificate
  chain on 2026-11-21, and Windows' saved copy of an expired certificate broke the check.
- The model import tools download no longer stops with "Blender 4.3.2 is no longer at ...
  (HTTP 403)". The file never moved: download.blender.org's protection turns some networks
  away (VPNs especially). Nucleus now gets Blender from one of its mirrors instead. If every
  source turns the computer away, the message says so and how to get the file in a browser;
  a Blender download saved in the tools' `downloads` folder is used as it is.

## 0.9.1 — 2026-11-21

### Fixes

- Model imports work on a Windows that writes decimals with a comma (German, French, Spanish,
  Portuguese and other number formats). On 0.9.0 they stopped while getting the fighters ready
  with "could not convert string to float". An import that failed this way works again after
  the update, with nothing to delete.

## 0.9.0 — 2026-11-21

Randall, the AI assistant, comes with SSBM Nucleus now, and you can connect your own AI to
Nucleus too.

### Randall and your own AI (MCP)

- Randall is now part of SSBM Nucleus. Open **AI** to ask him about your vault, your builds and
  mods on ssbmnucleus.net. He can find and download mods, recolor a costume or a stage, take
  portraits, sort your skins, make a build and install mods into it. Anything that changes your
  files asks you first.

- Randall's AI runs on your Patreon sign-in. **Randall settings** shows how much usage is left this
  month and when it resets.

- **Connect your own AI.** Settings > AI > **Connect your own AI (MCP)** gives you the
  command to add Nucleus to Claude Code, Claude Desktop or Codex. That AI gets Randall's tools:
  your vault, website downloads, model imports, builds, music, in-game tests and ISO export. If
  Nucleus is not open, connecting opens it. Your own AI does the thinking, model imports included;
  only tools that make pictures (material swatches for a recolor) use your Randall usage, as the
  chat does.

- Create a character and Import a stage model run through your own AI for now. In Randall's chat
  they say **Use MCP**.

- Settings has an **AI** category: connecting your own AI, the model import tools and the
  **Creation toolkit**, where porting fighters from other games and building custom stages come
  from (a copy of Nucleus's source you set up once), with a link to its setup guide.

- Randall can test a costume, character or stage in the game right in the chat: live video,
  controller play, progress and Stop. He can also turn an imported model into a new character
  with five costumes, portraits, stock icons, a select-screen icon and name banners. Paired
  fighters and Game & Watch are not supported yet.

- Recolors: Randall can find the textures to change on the 3D model, make material swatches and
  paint them through masks onto a copy of a costume. You see the changed pixels first, and you
  can undo or export the edit. Generated materials use some of your Randall usage.

- The workbench beside the chat shows what Randall made: the 3D model and a running game test, and
  for a recolor every picture he made. A model import opens it on the new costume in 3D once the
  costume is written; its steps are on its card in the chat. The 3D view shows the animation that
  is loaded (or Pose, which keeps your camera), another chat's model starts in its pose with a
  fresh camera, right-drag moves the model with your cursor, and **Reset the view** puts the camera
  back. A saved Stage Lab or Skin Lab session keeps its name in the workbench title.

- **Report this chat:** a small flag in Randall's chat sends that conversation privately to the
  developer when something went wrong. You can add a note and a contact, and the dialog shows
  exactly what is included before you send. Your AI key and computer username are never included.

- While Randall works, Enter queues your next message. **Send now** sends the queue in order,
  **Edit** takes a message back, and Stop keeps the messages not sent yet.

- Long tasks keep running with a **Still working** notice and a Stop button. Pressing Stop while a
  reply is finishing ends it as stopped and keeps what was saved. A message that fails to send no
  longer replaces what you typed meanwhile. A task left running when Nucleus closed is marked
  interrupted at the next start.

- Quick searches and lookups use a faster model in the same chat, with the same history and
  approvals.

### Model import

- Give Randall a model (a ZIP, GLB, glTF, OBJ, FBX, SMD or DAE file) and he fits it to a Melee
  fighter and saves the costume to your Vault.

- After an import, say what looks wrong ("the legs look wrong", "his head is too big", "he faces
  backwards") and Randall changes that one thing, builds the costume again and saves it beside the
  first. He can also leave a piece out, put one back, or make a part swing or hold still.

- A weapon the model carries beside it, like the sword of Clash Royale's Barbarian, goes in the
  fighter's hand.

- Randall tells you when the import's own check thinks the costume came out wrong, in the check's
  own words and not softened, instead of calling it done. The import card shows them too.

- A model that came without the texture files it names (an OBJ without its .mtl, a DAE or FBX
  whose pictures are not beside it or in its ZIP) is no longer imported all white without a word:
  Randall names the missing files and asks for a ZIP with them, or goes ahead without them if you
  say so. Your own AI hears the same over MCP.

- Stop ends a running import at once and saves nothing, and its card says Stopped. Asking to try a
  model again works after an import that failed or that you stopped.

- Model import's tools are now an optional download in Settings (AI > **Model import
  tools**), on Windows, macOS and Linux: Blender and the importer's Python, about 600 to 850 MB
  from blender.org, python.org and PyPI, so the installer stays small. Asked to import without
  them, Randall says so and the import's card has a Download button.

- The old model importer is gone; in chats from before, an old import's card shows its result
  without buttons.

### Art from your own game

- The character and stage select layout editors draw the select screen from your own copy of the
  game, instead of a picture that came with the app. The first time takes a few seconds. Until
  then, or if your game can't be found, the editor shows a plain panel.

- Stage select icons and banners, and the HUD, pause and series pictures, come from your own game.
  Nucleus makes them at setup and when you open a project. After this update it also makes any
  missing ones in the background from your vanilla ISO, so Tracker's stage icons show up without
  opening a project first.

- Dynamic Alternate Stages: the six competitive stages' loaders are rebuilt from your own stage
  files when you set them up. If Nucleus can't find a vanilla copy of one, the others still
  install and the Stages tab shows a warning.

### Tracker

- Shared and synced replays upload as the original replay file, so share links and the phone get
  every viewer fix. Fox's up-throw lasers now point the right way on share pages.

### Fixes, including ones you reported on Discord

- **Now Playing** has a new look: just the song name, on a dark bar that slides in at the top left
  for a few seconds, above the timer, and hides while the game is paused. Projects that have the code pick it up on their next export; an entry you
  changed yourself is left alone. A song name with a bracket or other symbol no longer loses the
  letter after it, and a very long name ends in "...".

- Fixed: with one stage page, L and R on the stage select screen no longer play the page sound and
  slide the icons in again. Projects pick this up on their next save or export.

- Fixed: a recording from a Dolphin window with an odd size (641×481, say) no longer fails to
  export. Before, the normal export saved nothing while Compress for Discord worked.

- Fixed: recording one replay stops by itself at the end of the game, and the video is the game's
  length. Before, it kept recording the "Waiting for game" screen until you pressed Stop.

- Fixed: changing the colour of Falcon Punch's fire no longer breaks the other Falcon Punch colour
  options or putting them back.

- Fixed: blue Jigglypuff keeps its bow in portraits taken with a saved pose.

- Fixed: "Drop to import" no longer stays on screen after you drop a file on a chat. A pose taken
  from the pose menu now becomes the skin's portrait, and the costume menu has **Pose**.

- Fixed: a portrait preview no longer shows the old picture through the new one.

- The model viewer lists every special move, air ones included, under Specials with a readable
  name (Jigglypuff's air Pound was under Other), Samus's Super Missile smash and Kirby's copied
  specials too. The viewer and the Pose Manager both call them "B" moves (Neutral B, Side B).
  Angled forward tilts and smashes, Kirby's mouthful, DK's cargo throws and an opponent's motion
  while being thrown have readable names too, the thrown ones under Grabs & Throws.

- Fixed SMD exports of community costumes with repeated mesh names, looping material references or
  empty textures.

- Fixed: Escape closes a costume's or stage's edit window, from its name field too (with an
  unsaved name, the first Escape puts the name back). The edit window no longer stays on top
  when you switch to the AI or another tab; it is still open when you come back to the Vault.

- Fixed: the 3D viewer's working folders (`viewer_*` in the data folder's scratch: a costume's, and
  the workbench's working copies) are removed when Nucleus closes, also with a viewer still open,
  and any left over are removed at the next start.

- Fixed: a cancelled model import no longer leaves Blender's and the importer's temporary files
  in the data folder's scratch. Each import keeps them in a folder of its own, removed when it
  ends, and the next start removes those an earlier version left.

- Fixed: `SSBM Nucleus.exe --mcp` no longer prints "Unable to move the cache" and GPU cache errors
  into your AI client's log while Nucleus is open.

- Fixed: the Import Vault window opens on Replace All with no file chosen every time, instead of
  keeping your last choice.

- **Export Vault** asks where to save the backup first. Cancelling there makes no backup; before,
  cancelling the save threw away the backup it had just made. Backups leave out the Tracker's
  replay-viewer animations (about 90 MB), which Nucleus downloads again when they're missing.

- Fixed: Create Project tells you when Dynamic Alternate Stages couldn't set up a stage, and the
  Stages tab shows those stages with an **Install Again** button.

- Fixed: a page you add in the stage select layout editor can be filled: right-click a "?" slot
  and pick its stage.

- Fixed: the project's Extras panel shows what's in your Vault right away, and restoring vanilla
  says "Restoring Vanilla" instead of "Importing".

- Fixed: the Poses and Generate CSPs windows no longer stay on top when you switch tabs, and
  Escape closes them. Generate CSPs shows the new portraits right after it makes them, and a new
  pose starts framed like the portrait.

- Fixed: right-drag in the Texture Lab and the Vault's 3D viewer moves the model with your cursor.
  Sideways it went the wrong way.

### Security

- Watch Lite: player tags and other text from a replay file can no longer run code in the page.
- Your own AI (MCP): Nucleus refuses network paths in any request, and asks you in its window
  before connecting a creation toolkit folder.
- Vault backups leave out your sign-in, your AI-client (MCP) settings and this PC's folders (replay
  and recording folders, My game and its delivery records, the clean ISO), and keep everything
  else, Tracker data included.
  Restoring a backup keeps the sign-in, settings and folders you have, never takes a network path
  from it, and can't write outside the Vault.
- Patreon linking only accepts a link that Nucleus started, and asks before switching to another
  Patreon account.
- Nucleus no longer passes its private keys on the command line, where other programs on the PC
  could read them.
- Website imports (Add to Nucleus links) ask first and name the site the file comes from.
- The app window has a Content-Security-Policy, so it runs scripts from the app only.
- Electron 44.11.5 with the latest Chromium fixes, and an updated image library (Pillow 13) in the
  model importer.
- The backend log no longer writes the app's session token (or any other key or token in a
  web address) into its request lines.
- Saving a file from a link (a pack, a patch, a mod Randall made) opens a Save window named after
  the file, in your Downloads folder. Before, its title was the download's web address, with the
  app's session token in it.

### Removed

- The older separate custom character and stage imports (from a ZIP, or by scanning an ISO) are
  gone. The Import page does both, as before: drop the ZIP, or scan an ISO there.

## 0.8.17 — 2026-11-09

- Fixed: a Fox or Falco gun model made from skinned meshes crashed the game as soon as
  the fighter used it (Falco's neutral-B froze after the audience gasp). Gun models now
  keep what they need to draw. Uploading a costume file such as `PlFcNr.dat` as a gun now
  says to upload `PlFc.dat`, which carries the gun, instead of failing with no message.
  And the × on an installed gun puts the vanilla blaster back from your vanilla ISO.

- Fixed: adding a second gun model to the vault no longer overwrites the first one's
  textures. Each gun now keeps its files in a folder of its own, and deleting a gun removes
  them. A gun added before this update keeps working as it is.

- Fixed: Tracker no longer counts a connect code as yours for good just because it was once
  the Slippi login on your computer, for example when a friend signed in to play. Only your
  current login is locked on the Replays page. An earlier login has an × like any other
  code; once removed it stays removed unless it becomes the login again. A code removed or
  added on the desktop now reaches your phone too. Before, a cloud sync put a removed code
  back and dropped a code you had added.

- Fixed: a long error message no longer pushes its OK button off the screen. The message
  scrolls inside the box, and Escape closes any notice or confirmation. Before, a long error
  could leave no way out but restarting Nucleus.

- Fixed: adding characters to a build you opened from its own folder (such as the ACE
  build, whose project file is `ace.mexproj`) failed with "No such file or directory:
  project.mexproj".

- Fixed: reordering a fighter's costumes keeps each team colour (red, blue, green) on the
  costume it named. Before, dragging a costume to a new slot could make it the fighter's
  team-battle costume in place of the one set for that team.

- The installer carries about 120 fewer program files. SciPy is gone (the few image steps
  that used it are now built in), and of the encryption library 7z import needs, only the
  four files it uses are kept. Fewer files is also fewer that Windows' Smart App Control
  has to vouch for.

- Windows: when Smart App Control blocks a file that comes with Nucleus, Nucleus now says
  so and names the file, instead of showing Windows error 0x800711C7. This is what made
  project creation fail for some Windows 11 users.

- Linux and macOS: Stage Creator now works. The 3D viewer that comes with Nucleus there
  draws stages as well as characters, so Create New Mod and Edit Textures on a stage's page
  open the stage with its animations and lights, as on Windows. Before, it failed with a
  message asking you to update Nucleus.

- Closing the window now quits Nucleus. The "keep running in the background" option, its tray
  icon, the close prompt and the Closing setting are gone; they only existed so Friends could stay
  online, and Friends was removed.

## 0.8.16 — 2026-11-04

- Friends has been removed. The Friends tab, messages, lobbies and the "open Friends when Slippi
  opens" startup option are gone; if you had that option on, Nucleus no longer starts with
  Windows. Discord sign-in stays in Settings for publishing and bug reports. The share button
  now just copies the link.

### Security

- Electron 44.10.2 (Node 24.22.2 and the latest Chromium fixes).
- Nucleus no longer reads file types from `mime.types` files on Windows, which any
  user on the PC could create (CVE-2024-3220).
- Updated filelock, which the bundled libraries use for lock files.

### Changes and fixes

- Fixed: removing a custom fighter no longer unpairs or re-pairs the fighters
  around it in the roster (Any Climbers pairs and other sub-fighters).

- Fixed: after a custom fighter is removed, Nucleus no longer sees leftover copies of
  the roster's last fighters (in Any Climbers, the CSS icon check and Randall's project
  tools).

- Fixed: interrupted texture matching restores Dolphin’s previous texture-dumping
  setting and removes unfinished copies on restart.

- Fixed: bulk stage renders recover progress and previews after reconnecting, and
  interrupted renders clean up on restart. Stop keeps the previews already drawn.

- Fixed: bulk portrait retakes recover progress and previews after a connection drop,
  and interrupted retakes clean up on restart.

- Fixed: built-in character setup reconnects to its progress and reports interrupted
  builds after restart, with temporary recolors cleaned up.

- Fixed: cancelled or interrupted ISO scans clean up their temporary files, and the
  next start reports an interrupted scan.

- Fixed: after in-game tests or screenshot captures, loading or reconnecting the window
  no longer downloads every screenshot they took again.

- Fixed: Settings → Cloud now shows what the cloud sync and the automatic processing are
  really doing. A sync that fails or stops making progress says so instead of reading
  "Syncing…" until a restart, and failed uploads stay listed after the combo details are
  sent. Signing out of Patreon while Nucleus can't reach its backend now finishes the next
  time Nucleus opens, linking a different Patreon account clears the previous account's
  phones and pairing code, and replays whose file changed are uploaded again. Replays,
  Combos and the Stats panel no longer stay on "scanning" until a restart when a scan
  fails; they show what went wrong.

- Fixed: first-time setup keeps going if you leave the setup screen while your ISO is
  being checked, and only shows "Get Started" once setup has really finished. If Nucleus
  closes during setup or an in-game test, the next start cleans up and tells you once.
  In-game screenshot captures no longer get stuck after a connection drop or a failed
  start, and a test's Dolphin window can no longer stay open after its test ends.

- Fixed: if Nucleus stopped unexpectedly during an export, a patch or first-time setup,
  the tool doing the work kept running in the background and could still be writing files
  after Nucleus restarted. It now stops with Nucleus.

- Exports, patch builds and bundle installs now show a failure instead of hanging, and a
  failed bundle reinstall no longer breaks the copy you already had. A bundle install that
  could not turn on HD textures now says so, and failed exports and bundles no longer
  leave temporary files behind. If Save stopped partway, saving the same ISO again now
  works.

- Watch with mods now picks up a watch that is already running when you reopen its popup,
  and Stop only stops the watch it was opened for. Recording settings (frame and audio
  dumping, aspect ratio, Gecko codes) are put back even if Nucleus closed mid-recording,
  and a Dolphin that crashes mid-watch now shows an error instead of looking finished.
  Watch Lite now draws a character downloaded after it first looked, and one failed
  request no longer leaves every later clip as dots.

- Fixed: after a costume check in game, Nucleus could mark the Dolphin slot free a moment
  before the check had really finished with it. Each in-game test also leaked a small
  Windows handle until Nucleus closed.

- Linux: after an update relaunched Nucleus, a data move you had scheduled was skipped
  and moving data stayed unavailable until the next restart; it now runs. When Nucleus
  cannot replace itself (not started from an AppImage), the downloaded update it tells
  you to install by hand is now kept instead of deleted.

- Fixed: a 3D viewer whose connection dropped (in Skin Lab, the model lab or a stage
  preview) could keep showing its last picture while Nucleus thought it was fine; it
  now reopens. The animation timeline also stops counting when its viewer disconnects.

- Fixed: a Vault merge that failed partway (a full disk, say) left some of its files
  behind, so the next merge skipped those items as already there. Clear Storage now waits
  until a running restore finishes, and a quick backup's success message no longer wipes
  out a later error.

- Discord sign-in is steadier: a second Sign in click, or a slow answer from an earlier
  try, can no longer sign you in as the wrong account or mark the new try failed, and a
  dropped connection while you sign in no longer hides the Discord row.

- Leaving Settings while an update downloads no longer loses track of it: coming back
  shows the download still running instead of an Update button that fails.

- Automatic replay processing and cloud upload now start even when Nucleus could not
  read their settings right at launch; before, they stayed off until the next restart.

- Signing out of Discord in Settings now signs the Upload tab out at once. If the
  Discord sign-in cannot start because another program is using its port, Settings
  says so instead of waiting forever.

- Fixed: Test in game could report Dolphin as busy until restart when Windows
  briefly held the lock file as the previous test ended.

- Fixed: after a failed first-run setup, Try Again with the Melee ISO Nucleus found
  on its own asked you to pick an ISO instead of starting setup again.

- If Nucleus closes in the middle of a Vault restore, the next start cleans up after it:
  the uploaded backup and the half-built copy are removed, your old vault is put back if
  the new one had not gone live yet, and a notice says what happened.

- Switching projects can no longer send an edit meant for the old project into the new
  one: a request made for a project that is no longer open is refused, and the screen
  reloads for the new project. A project that fails to open now leaves the old one open,
  and Close and Switch Project wait while costume moves are still saving.

- If Nucleus's backend (the part that does the work) stops while the app is open, the
  window now says so and offers Restart. Before, every screen failed or kept loading
  with no explanation.

- **Any Climbers:** a pair now shows its own stock icon in a match, and the icon follows
  D-pad switching. Pairs used to show the stock of the character the leader was copied
  from. Both fighters also start apart, as the Ice Climbers do, at the start of a match
  and on the respawn platforms, and Test In Game builds now include what makes a partner
  follow. Rebuild your ISO to apply these.

- **Any Climbers:** adding a character no longer moves a pair onto the wrong partner, and
  the partner of a pair can now be a character that was itself built as a pair.

- Removing costumes now keeps a character's team colours on the right costumes. They used
  to keep pointing at the old slots, which could show the wrong art in team battles.

- Fixed: watching a playlist (Watch 25 combos, or several games from Replays) shrank
  Dolphin to a dot in the corner of the popup since 0.8.14. The playlist popup now shows
  the game the way Watch replay does, sized to the window, with Pop out and Stop.

## 0.8.15 — 2026-10-23

### Security

- **Safer mod imports.** The bundled Brotli decoder is updated: a crafted .7z mod could
  corrupt the app's memory while it was being imported (CVE-2026-111497).
- **Compromised certificates are no longer trusted.** The app drops the eMudhra/emSign
  certificate authorities whose keys were exposed this week, so the connections it makes
  for downloads and cloud features can't be intercepted with certificates from them.
- **Image library update.** Pillow 13 fixes two image-file vulnerabilities
  (CVE-2026-112900, CVE-2026-112398). Neither was reachable in a standard install, but
  both are patched.
- **Patched Python runtime.** The app's bundled Python is now 3.13.17 on Windows and
  3.12.15 on macOS and Linux. Among other fixes, a crafted zip mod can no longer exhaust
  memory while it is unpacked (CVE-2026-15310), and a TLS crash is fixed (CVE-2026-19445).
- **Electron 44.9.3.** The app shell picks up Electron's latest security fixes.

## 0.8.14 — 2026-10-22

### New

- **Watch Lite shows much more of the game.** Hit sparks by element (fire, electric, slash,
  darkness, ice) at the game's own size, the hit's shake, shield hits that tear the
  bubble, tech rays and rings, dust from dashes, turns, jumps and landings, KO blasts at
  the screen's edge, star and screen KOs, sword trails (Marth, Roy, Link, Young Link and
  the Beam Sword), missed-tech bounces and shield breaks. A fighter that gets hit flashes
  with the hit's element, and invincible fighters get a steady outline (on the respawn
  platform and after it, on the ledge, after a wall tech).
- **Watch Lite plays doubles and free-for-alls.** Every game with two or more players gets
  the Lite button, including games you watched rather than played. Team games are drawn
  in team colours and titled by team (the combo banner and timeline stay 1v1).
- **Settings > Cloud explains itself.** The Cloud card says what the $5 tier gets you (your
  replays on your phone), shows the phone app, and links Patreon right there. The Cloud
  library card is shorter and easier to read. Paying for the first time turns on
  processing and syncing new replays, unless you turned them off yourself.
- **A cleaner codes manager.** One list of what's in the build, a search box, the Slippi
  Dolphin codes folded into one line, and a fixed size that doesn't jump when you open a
  category. **Now Playing** (the song name at match start) is in the code list under
  **Quality of life**, so builds made before it existed can add it too.
- **Watch and Watch Lite popups scale with the window.** Watch Lite's stage, side panel
  and timeline grow together; the full Watch popup plays the game inside it, with
  Dolphin's own windows kept behind the app until you press **Pop out window**.

### Fixes

- **Watch Lite items look like themselves.** Items, projectiles and Randall's cloud are
  drawn by Watch Lite at the game's sizes. Link's bombs and boomerang, Yoshi's egg (thrown
  and as his shield), Bowser's fire breath, Din's Fire and PK Fire no longer show as dots,
  an exploded bomb no longer leaves one, and a held item stays in the fighter's hand until
  it's thrown instead of floating where it was pulled.
- **Watch Lite on Yoshi's Story.** Shy Guys that get hit show their hit spark and tumble
  off, and fighters standing on Randall no longer sink into the cloud.
- **Test in Game's Open Dolphin window** comes to the front reliably.

## 0.8.13 — 2026-10-21

### New

- **Watch Lite draws every vanilla stage.** Stages come from the game's own
  collision, moving parts included: Yoshi's Story's cloud, Fountain of Dreams'
  platforms, Pokémon Stadium's transformations, Mute City's track, Rainbow
  Cruise, Venom's Great Fox, Brinstar's breakable supports, Corneria's cannon,
  Poké Floats and the rest.
  Stages that used to be missing (Kongo Jungle, Mute City, Rainbow Cruise,
  Brinstar Depths, Big Blue, Icicle Mountain) now show up, and every stage has
  its real shape. The camera keeps the platforms in view, in small clip cards
  too. When a replay doesn't record enough to place a moving part exactly,
  Watch Lite draws the stage's base instead of guessing.
- **Watch Lite draws shine, projectiles, items and stage objects.** Fox and
  Falco's shine, Fire Fox and Fire Bird flames, shields tilting with the stick
  and the respawn platform all show as they do in game. Lasers, fireballs,
  PK Thunder, Din's Fire, arrows, needles, bombs and the rest have their real
  shape and size, as do items and Pokémon.
  Stage objects show as they do in game: Shy Guys, Birdo, Tingle, Onett's and
  Mute City's cars, Banzai Bill and the Flat Zone tools.
- **Now Playing in new projects.** New projects show the current song's name in
  the top-left for five seconds at the start of each match. It is an ordinary
  code in the project's code list, so you can switch it off there. Existing
  projects are unchanged, and ACE-based builds, which have their own song
  display, are skipped.

### Fixes

- **Watch Lite plays netplay replays smoothly.** Rolled-back frames are no
  longer shown, so fighters stop jumping backwards and the clock matches the
  real game time.
- **Watch Lite draws fighters correctly.** Fighters no longer vanish for a
  moment (Game & Watch standing still, entrances) or turn into a dot in
  throws, shields, crouches, being carried or rarer moves, and a KO'd fighter
  no longer leaves a dot at the blast zone. A fighter the game hides (in a
  barrel, swallowed, mid-teleport) is hidden too. Fox and Falco lasers fly at
  their real angle, including reflected and aerial shots.
- **Replays: months load reliably.** Opening a month sometimes showed nothing,
  and its page buttons stayed stuck, while opponents' Slippi ranks were still
  being looked up. Rank lookups now go out one at a time, and never twice for
  the same player.
- **Mac: Nucleus says when macOS is blocking your ISO.** If macOS privacy
  settings keep Nucleus out of the folder your ISO is in (Documents, Downloads,
  Desktop or an external drive), setup now says so and where to allow it,
  instead of reporting that no vanilla ISO was found or that it isn't vanilla.
  The macOS permission prompt now also explains why Nucleus is asking.
- **A rejected ISO says why.** Setup and Settings name the problem: a
  compressed image (RVZ, GCZ, CISO), an NKit image, another region or revision
  of Melee, a trimmed dump, or a 1.02 disc whose contents were modified or
  scrubbed, with what to do about it.
- **Mac builds are back.** Mac skipped 0.8.12 while Apple's notarization was
  blocked; 0.8.13 brings the Mac up to date.

## 0.8.12 — 2026-10-17

### New

- **Emoji in Friends chats.** A smiley button beside Send in Global Chat, friend
  chats and group chats opens a Discord-style picker with search, category tabs
  and your recently used emoji. Emoji typed with Win+. or pasted work too, and a
  message of only a few emoji shows large. A Melee tab adds every character's
  stock icon as a custom emoji (`:fox:`), drawn from each player's own copy of
  the game. A full lobby's room chat gets the same button.
- **Friends is one list.** Your friends come first, then a new **Also on
  Nucleus** section lists everyone else online, with their code, in-game status
  and an Add button. Adding someone moves them into your sent requests, then into
  your friends once they accept. A friend's chat opens beside the list and a full
  lobby's room chat sits under the room, so Global Chat keeps the middle of the
  page. The friends list stays visible while you're in a lobby.
- **Global Chat is readable before you sign in.** Signing in with Discord is only
  needed to post.
- **L alternates on the character select screen.** In the CSS layout editor, give
  a fighter a list of alternates (or add them from each fighter's row in the icon
  list), then tap L in game to scroll through them (Luigi, Luigi & Boo, Dr.
  Luigi...). The portrait switches right away, and the alternates need no icon of
  their own on the grid. The idea comes from the ACE Build's L-press fighters.
- **No music option for watching and recording replays.** The Watch popup and the
  playlist popup (Replays and Combos tabs) have a "No music" checkbox next to
  Widescreen. It mutes the stage and menu music; sound effects, voices and the
  announcer stay.
- **Falco's Spooky Phantasm side-B imports.** Its DATs import as afterimage
  models. Installing one preserves other fighter edits, and choosing a color extra
  or Restore Vanilla brings the original afterimage back. Imported models can be
  renamed or deleted.
- **Large-roster warning.** Projects with more than 63 fighter entries (including
  hidden fighters and partners) show a Slippi desync advisory in the project, Add
  Characters and export views, based on reported desyncs. It is a warning, not a
  character limit, and it does not mean smaller rosters are safe.
- **Recordings work out of the box on Windows.** ffmpeg now ships with the
  installer. Before, recording a replay without ffmpeg on your PATH saved a huge
  silent video.
- **Skin Creator sorts textures** into Model, Low-poly model and Animated
  sections, so you can tell which model each texture belongs to.
- **The Windows installer is signed** (Ottawa Studios, LLC), so Windows no
  longer warns that it comes from an unknown publisher.

### Fixes

- **Cloud sync no longer stops silently.** Signing out of Patreon, or an expired
  link, stopped background uploads until Settings → Cloud was opened again. Sync
  now resumes as soon as you link again, and being offline while that card is
  open no longer turns it off. While a sync runs, the card shows "Checking what
  your vault already has" with a count before uploads start, and says when
  progress stops. New games upload before the slower refresh of games already
  synced.
- **The Friends tab no longer reloads every time you open it.** It shows what it
  had right away and refreshes in the background, and a brief reconnect no longer
  shows an error in Global Chat.
- **Custom characters scanned from other builds keep their Classic intro and
  ending.** Missing files could crash Classic for fighters such as ACE Wolf.
  Rescanning the source build fills in older vault packages; characters already
  installed in a project need the repaired package installed again.
- **Skin Creator keeps full texture detail.** It loads the original pixels for
  painting and PNG export instead of a downscaled copy, including when switching
  between Popo and Nana.
- **Failed replay recordings say so.** Missing audio or a failed encode is
  reported instead of saving a silent video as a successful recording, and
  partial MP4 files are removed.
- **Test in Game starts much faster.** The vanilla test project is built once and
  reused, instead of spending about 3 minutes on "Building... 6%" for every test,
  and the progress bar shows real progress.
- **Replay stats from rollback games** keep correct timestamps, times no longer
  show as "0:60.0", and one unreadable replay no longer stops a scan.
- **Duplicate and deleted costumes behave.** Costumes imported at the same time
  keep separate identities and files, deleting an older duplicate removes its
  stale cards, and a deleted costume no longer comes back selected.
- **Portraits and stock icons** for costumes with paletted (CI4/CI8) textures use
  the right colors.
- **Music previews** regenerate outdated or incomplete audio, and changing a song
  while a preview is open no longer fails on Windows.
- **Removing a fighter from a project no longer deletes Captain Falcon's icon.**
- A successful batch character install no longer shows an error.
- A corrupt or encrypted .rar says it can't be opened instead of "could not
  detect mod type".
- Settings → Cloud shows a plain message when the vault is offline instead of an
  error page.
- Files held by antivirus or Windows indexing are retried instead of failing the
  save or install.
- Temporary backup and mod-export ZIPs are cleaned up after the download finishes
  or is cancelled.
- Every mod import goes through one hardened archive extractor, and the app's
  local server only answers requests addressed to your own PC.

## 0.8.11 — 2026-09-28

### Fixes

- **Added characters no longer crash single-player.** Adventure no longer
  crashes at the Brinstar escape cutscene with a custom or clone character
  (projects made before this update are repaired on the next export), and
  finishing Classic, Adventure or All-Star no longer crashes after the credits
  when a character has no ending movie or congratulations images: Nucleus uses
  a stand-in instead.
- **Free space no longer breaks single-player or the title screen.** It used
  to delete every movie, so finishing Classic, Adventure or All-Star crashed
  after the credits and the title screen crashed after a minute idle. It now
  replaces the vanilla movies with short stand-ins (about 790 MB still freed)
  and never touches added characters' movies. Builds that already lost their
  movies get them back as stand-ins on the next export.
- **Custom music loops cleanly in game.** Songs you add or give a new loop
  point no longer click every second or so, or glitch at the loop, when played
  in Melee. Music added before this update is fixed when you save its loop
  again or re-add it.
- **Playlist recordings keep their audio.** Recording a replay playlist no
  longer leaves a 0-byte mp4 and a silent video when the playback window
  resizes mid-recording; every game is saved in full, with sound.
- **"Currently in MEX" shows what is really in your project.** Nucleus now
  reads the project's files for the HUD (pause screen, percent font,
  Ready / Go / Game), the character select icon grid, doors and background,
  and the stage select background. Ready / Go / Game packs no longer show up
  under Percent Font (older projects are fixed automatically), a failed icon
  grid install is no longer shown as installed, a project made from an
  already-modded ISO shows "Custom (unknown)" instead of Vanilla, and the panel
  refreshes when you switch projects.
- **Switching percent fonts or Ready / Go / Game packs leaves nothing behind.**
  Installing one now clears the previous one first, and both pages have a
  Restore Vanilla button.
- **Character extras show the right "Current" reading.** The card reads effects
  where installs actually write them, so it no longer shows another effect's
  colors or calls untouched effects "Custom". It says "Unknown" or "Can't
  detect" when it can't tell, shows installed image shines and move parts, and
  names the vault mod that's installed. Installing into a rebuilt effect file
  could recolor the wrong particle colors; that's fixed too.
- **Selections stay correct after deleting.** Removing a stage skin no longer
  leaves it selected ("0 removed, 1 failed"), and deleting or dragging a
  costume no longer moves your selection onto a neighbouring skin, so
  "Delete Selected" removes exactly what you picked.
- **Custom CSS backgrounds are less likely to freeze the character select
  screen:** portraits are compressed a little earlier when a custom background
  needs the memory.

### Changes

- **Restore the vanilla CSS background.** The Character Select > Background
  page has a "Restore Vanilla Background" button that puts the original
  background back into your project without touching your characters, stages,
  music or other menu mods.
- **Skip Slippi SSS can be turned off.** It is still on by default, and turning
  it off breaks the ISO on Slippi Dolphin (it crashes at the stage select).
  Only untick it in the Codes menu for a Slippi Nintendont (console) build that
  crashes at stage select; later exports leave it off.
- **Mobile replays: rewind 5 seconds and change playback speed.** The phone
  replay player has back and forward 5-second buttons and a speed picker from
  0.25x to 2x, in both the game view and the combo theater.

## 0.8.10 — 2026-09-25

### Fixes

- **Export ZIP and bundle downloads really download now.** 0.8.9 fixed the
  missing access token, but a custom character's or custom stage's Export ZIP
  and a vault bundle download still did nothing: the app treated the click as
  leaving the page and cancelled it.
- **Import from ISO finds the skins a Nucleus build added.** Scanning a Nucleus
  or m-ex build only looked at the vanilla costume file names, so the skins the
  build added were never found and the scan said there were none.
- **Jigglypuff headband skins no longer show grey blocks on the headband** in
  portraits and the animation viewer. Her hats carry a low-poly copy and a metal
  copy the game never draws, and Nucleus drew all of them. Use Retake CSP for
  portraits made before this update.
- **Replay sync no longer fails when the same game is in two folders.** Every
  sync with such a pair failed and saved nothing; the game now uploads once and
  both copies are remembered.
- **The Discord link in the app works again** (it now uses the permanent invite).

## 0.8.9 — 2026-09-21

### Fixes

- **Export buttons download again.** Exporting a skin or stage from the Edit
  window, exporting a custom character or custom stage, downloading a vault
  bundle, and every Export button on the Menus page silently did nothing. The
  download link was missing the app's local access token.
- **The CSS layout editor shows character icons again** instead of plain white
  boxes (same cause). The Game & Watch colour creator's preview is fixed too.
- **Icon packs keep custom characters' icons.** A pack of `=name.png` icons
  dropped every non-vanilla character's icon, and a `mexSelectChr.dat` without
  its `MxDt.dat` imported nothing. Unnamed icons are kept as "Extra Icon N" so
  you can rename them.
- **Giga Bowser can be set up again after you delete him.** Building him threw
  away the files needed to rebuild him, so after a delete he could not be
  rebuilt and Giga Bowser skins were refused. If this already happened to you,
  re-run first-time setup from Settings once.
- **Jigglypuff's hats stay on her head** in the skin editor and the animation
  viewer.
- **A failed replay recording no longer leaves replay playback stuck at 4:3.**

### ACE build characters

Re-scan your ACE ISO once after updating so characters you already imported
pick up these fixes.

- **ACE characters work on projects that were not made from the ACE patch.**
  Metal Mario's side-B cape, and other clones whose specials use a vanilla
  character's items, froze the game; the item part of m-ex's clone patch now
  travels inside those characters' files. Raichu and Skull Kid froze while the
  match loaded because files their code loads were never packed; they are now
  included. Meta Knight froze on every project because our build tool dropped
  two bones from his skeleton; that is fixed.
- **ACE's playable Giga Bowser imports** as "Giga Bowser (ACE Build)" instead of
  being skipped.
- **Custom characters say the right name.** Every imported ACE character was
  announced as one other character (usually Lucas TDX), because the install
  reused the source build's sound number, which means something else in your
  project. Announcer lines are now matched by the audio itself: a character
  that uses a vanilla name points at it, its own custom line is added once
  and shared, and a character with no line of its own says "Bonus Character"
  (made from your own ISO's narrator clips).

### Replays

- **Widescreen.** Watch with mods and playlists have a "Widescreen (16:9)"
  option that shows more of the stage instead of stretching the picture;
  recordings are saved as 16:9 video.
- **Playlists of whole games.** On the Replays tab, "▶ Play [N] games" queues
  your latest games, or tick games to pick exactly which (shift-click ticks a
  range). Ticked games play in the order you ticked them.
- **One video per game.** Recording a playlist saves each game as its own
  video in the folder shown in the popup, and "Compress for Discord" compresses
  each one to fit 10 MB. Long single recordings that used to go over 10 MB now
  fit.

### Cloud sync

- **Uploading your games is about 5x faster**, newest games first, so recent
  games show up on your phone right away. Games already uploaded are not sent
  again.

## 0.8.8 — 2026-09-15

- **Building an ISO works again.** 0.8.7 could not export at all: every build
  ended in "Export failed", including a project with nothing added. 0.8.7 added
  a final disc-padding step to the export so the game's last file read stays
  inside the image; that step reopened the finished ISO for itself while the
  export was still holding the file open, so it failed every time. The padding
  now runs after the export lets go of the file, and it still does its job.
  Nothing in your project was harmed by the failed builds -- update and rebuild.
- **Export failures now report the actual error.** The failure above filled the
  Export Failed box with internal debug text about portrait compression and
  never mentioned the cause, because the app could only read an error message
  that arrived on a single line. It now reads the whole message either way.

## 0.8.7 — 2026-09-14

### Any Climbers

- **Dying after switching characters now costs a stock and respawns the pair
  together.** Previously the newly controlled partner could die without losing
  a stock, while the other fighter lingered on the respawn platform. This also
  fixes dying again before that delayed partner returned. Rebuild your ISO to
  apply the fix to an existing project.
- **A pair's leader now plays exactly like the character it was built from.**
  The leader is a copy with its own identity, and Melee's character code asks
  "which character am I?" in about a hundred and thirty places before it lets a
  move happen. Those checks failed for every pair: Link and Young Link could
  never fire the hookshot in the air, Kirby's inhale could not copy an ability,
  Captain Falcon's and Ganondorf's dives lost their flame, and the same held for
  Fox, Falco, Marth, Roy, Pikachu, Pichu and the rest wherever the game checks.
  The build now tells the game the leader's original character from the first
  frame of the match, so all of those checks pass.
- **The swap fix from 0.8.6 now reaches projects made before it.** Each export
  only ever added the pair engine code if it was missing, so a project first
  built on 0.8.5 kept the 0.8.5 code, and swapping to a dead partner could
  still lock you out. Exports now replace an older copy of the engine code.
- **Kirby can copy a pair's leader.** Inhaling and swallowing the leader used
  to freeze the game the moment the ability was granted, because the game
  loads copy abilities at the start of a match for the characters it finds
  there, and a pair's leader was not one it knew. The build now loads the
  original character's ability for a pair, so Kirby copies it exactly as he
  would from that character.
- **Kirby's copied specials no longer draw his Final Cutter sword in a build
  that contains a pair.** Pairs used to bundle an extra m-ex function patch
  whose effect hook sent every fighter's effects through the spawning
  fighter's own effect bank, so a Kirby wearing any hat drew Kirby's effects
  (Falcon Punch showed the sword, Warlock Punch crashed at its end). The pair
  fixes above already cover what that patch did, so pairs no longer ship it
  and rebuilding your ISO removes it from an existing project.

### Elsewhere

- **Hidden the unfinished Agent tools settings in release builds.** The panel
  was visible even though its backend was disabled, so it displayed a 404 error.
- **Menu files import under any name.** A character-select, stage-select,
  pause or HUD file is now recognised by what is inside it, so a background
  downloaded as "Halo3CSS.dat" imports from the main Import button instead of
  failing with "unsupported file type". Only a file called MnSlChr was
  recognised before.
- **Giga Bowser and wireframe skins no longer create phantom characters.** A
  bulk pack containing a Giga Bowser costume used to add a nameless "G" card
  to the Characters grid, and wireframe costumes were filed under Young Link
  because the file reader had the two mixed up. Giga Bowser costumes now go
  to the built-in Giga Bowser (set him up first), wireframe costumes are
  named correctly and refused with a message until wireframe fighters are
  supported, and an existing phantom card is hidden from the grid.
- **The Menus tab remembers what is installed.** The "Currently in MEX" panel
  for backgrounds, doors, icon grids, pause screens and fonts forgot its
  contents as soon as you left the tab and showed the default again. Installs
  are now recorded with the project and shown when you come back.
- **Exported discs no longer end exactly where the last file does.** Melee
  reads files in 32-byte steps, and an image that stopped on the last byte of
  its final file could send that last read past the end of the disc. Every
  export now finishes with padding and on a sector boundary.
- **The user guide was refreshed** with current screenshots and updated
  pages for the vault, Install tab, tracker and settings.

## 0.8.6 — 2026-09-13

### Any Climbers

- **Test in game works on a pair you have not installed yet.** Pressing it
  straight after creating a pair failed with "Custom character archive not
  found". A pair is stored as a recipe rather than a built fighter, and the
  test build was the one path that never built it. It now builds the pair
  against its own throwaway project.
- **You can no longer swap to a partner who cannot act.** Swapping to a dead
  character left you unable to swap back or pause, and swapping while your
  partner was still respawning crashed the game. The D-pad press is now ignored
  unless both fighters are in a state they can be driven from.
- **Nana no longer appears in the partner picker** while a project is open.
  She was listed as a broken tile and could not be chosen anyway.

### Elsewhere

- **Reordering skins in the ISO editor no longer opens the import dialog.**
  Dragging a card also dragged its portrait as a file, and the app tried to
  import its own thumbnail. Images and links can no longer start a native drag
  anywhere in the app, and the version number in the header is no longer
  selectable text.
- **Bug reports from macOS and Linux are verified end to end.** Nothing was
  broken, but until now every report had come from Windows. The build now
  checks the report path on each platform.

## 0.8.5 — 2026-09-13

### Any Climbers

- **Build an Ice Climbers pair out of any two fighters.** A **New Climbers**
  card in Custom Characters opens a character select: pick a leader and a
  partner from their icons, and Nucleus builds the two of them into one CSS
  slot that plays the way the Climbers do — you control the leader, the partner
  follows you. Melee already treats a character as up to two fighters, which is
  how the Climbers and Zelda/Sheik work, so none of this is faked. The one
  thing the stock game will not do is hand a partner Nana's follow-the-leader
  AI, because it checks specifically for Nana; Nucleus adds the code that
  generalises it. Combinations the engine cannot manage are shown dimmed with
  the reason rather than hidden — the Ice Climbers cannot lead, and Zelda and
  Sheik cannot follow. The finished pair arrives in your vault as an ordinary
  custom character, so it installs, exports and deletes like any other.

### Skins and portraits

- **Skin Creator: layers.** A Layers tab beside the color palette stacks your
  edits the way paint.net does — add, duplicate, reorder, hide, merge down, set
  each layer's opacity and blend mode (Multiply, Screen, Overlay, Additive and
  the rest), and paint on whichever layer is selected. Erasing on an upper layer
  reveals the one below instead of punching a hole in the texture, and a PNG
  import lands on the selected layer so you can dial it back instead of
  overwriting everything. Layers last for the editing session: the game only
  ever takes a flat texture, so saving writes the flattened result.

- **Selecting an area behaves like a real editor.** The selection box can be
  moved by dragging its middle and resized by its edges and corners, Shift
  squares off a new one, and Ctrl+A / Ctrl+D select all and clear. Its outline
  is now drawn a couple of pixels thick on screen instead of being scaled up
  with the pixel grid, which made the dashes enormous when zoomed in.

- **Undo no longer misses clicks.** Finishing a stroke briefly handed the canvas
  back to the texture loader, and painting and undo are both disabled while that
  happens — so an undo click (or the start of the next stroke) in that moment
  did nothing at all.

- **Export a portrait, stock icon or stage screenshot as an image.** Hovering
  any of them in a costume's or stage's edit window now offers an Export button
  along the top, opposite the buttons that replace them.

- **Watching replays finds Slippi's playback build on Linux again.** Nucleus
  only knew the netplay AppImage's filename, so on a perfectly good install it
  reported "Slippi playback Dolphin not found" and refused to play anything.

- **You choose which kind of stock icon to generate.** The icon tile in a
  costume's edit window now offers both looks instead of picking one for you:
  recolor the vanilla pixel icon, or render this model's head in 3D. Whichever
  you press is what you get; if that look cannot be built for a skin, it says
  so and points at the other one.

- **Skin Creator: replace one color everywhere.** The new replace tool recolors
  every pixel of the color you click across the whole texture, not just the
  patch under the cursor like the bucket. A Match slider widens what counts as
  the same color for shaded and photographic textures.

- **Skin Creator: select an area to paint inside.** Drag out a selection and
  every tool — pencil, eraser, bucket, replace — stops at its edge, so a change
  cannot bleed into the part of the sheet next door.

- **Skin Creator: work from a reference picture.** A new Reference tab holds the
  image you are matching. Click it to eyedrop any color straight into your
  brush, or pull out its palette and paint from those swatches.

- **Skin Creator: see where a texture lands on the model.** Picking a texture
  now flashes it on the 3D preview, so you can tell at a glance which part of
  the character a sheet actually paints. The target button beside the texture
  name repeats the flash. It is only a flash — your pixels go back untouched,
  and it counts as neither an edit nor an undo step.

### Friends

- **A message reaches you wherever you are in the app.** Notifications used to
  fire only while the Friends tab was the tab you were looking at — so a message
  that arrived while you were browsing skins, editing a costume, or had the
  window minimised mid-game never said anything. They now come from the app
  itself: any tab, either mode, and while minimised. Nucleus mode shows how many
  people are waiting beside the wordmark, the Friends tab carries an unread
  count, an unfocused window flashes in the taskbar, and clicking a notification
  brings Nucleus up on that conversation. Still messages and friend requests
  only — nobody needs a popup because a friend came online, and a pile of
  messages waiting for you arrives as one "12 new messages" notification rather
  than twelve of them.

- **Play invites wait for a friend who is offline.** Typed messages have been
  held for up to 30 days since 0.8.3, but an invite sent to someone who was not
  online was simply dropped. It now waits with the rest and arrives the next
  time they open Nucleus.

### Tracker

- **The app stays responsive while your library updates.** Indexing replays and
  finding combos now happen in a separate background process that yields to
  whatever you are doing, instead of competing with the window for the same
  CPU. This build re-reads every game you have to pick up the new combo timing,
  so the pass is a long one — before, it made everything else crawl, and
  clicking **Watch** could leave the popup sitting on "Loading…" for a long
  time. Nothing about the passes themselves changed: they are still
  incremental, still resumable, and the Sync panel still reports them.

- **Watching a replay with a custom skin or stage works again.** Picking any
  skin failed after about a minute with "build worker never became ready",
  while an unmodded replay played fine. Nucleus builds the cosmetic ISO for
  that one replay in a second, hidden copy of itself, and since 0.8.0 it could
  no longer log in to that copy, so the build never started. Behind that sat a
  second fault: the finished ISO was looked for under the wrong name, so a
  build that worked would still have timed out after fifteen minutes. The
  progress now counts up while the ISO builds, and a build that fails says why
  instead of running to the timeout.

- **Watching a modded replay no longer discards an export you have not saved
  yet.** The hidden copy ran the startup sweep of the output folder, which is
  where a finished ISO waits for you to press Save.

## 0.8.4 — 2026-09-10

Scanning a modded ISO is the centre of this release: stage previews are
rendered without building an ISO, the results screen was redesigned, .rar
archives import, and a build's own stock icons come across. Music gains real
listening controls, and several editing screens keep up with what you just did.

### ISO scanning and importing

- Fixed ISO imports doing nothing when selected through **Import** or dragged
  into the vault. Windows builds now test both entry points before packaging.

- **.rar archives now import.** Drop one on the window or pick it with Import,
  the same as a .zip or .7z, including .rar files found inside a container
  archive. An archive that cannot be opened says so instead of reporting that
  no mods were found.

- Redesigned ISO scan results with content categories, image cards, clearer
  skin selection, and separate counts for added items and skins ready to import.
  Partial failures retain successful additions. Removed the large summary header
  and vanilla-file counts; already-imported content shows its saved vault images.
  Flat rectangular category tabs replace the summary cards, with simpler image captions
  and no repeated section titles.
  Portraits and icons use uniform sizes and preserve the full artwork.
  Result images and names share a bordered card, without repeated “Added” badges.
  Categories use Character skins, Stage variants, Custom characters and Custom
  stages throughout the menu, in that order. Result columns expand to fill the window.

- Simplified ISO import completion: **Import & finish** saves selected character
  skins, plays the success sound and returns to the vault. Closing no longer waits
  for temporary-file cleanup or silently discards a selection on an outside click.
  Partial failures keep their cards and errors visible; refresh failures can be
  retried without importing twice. **Done** confirms already-saved content.

- **ISO scanning now keeps a build’s real stock icons.** Modded discs store
  their icons in the m-ex table, which the scanner skipped outright — so every
  skin imported from one arrived with a stand-in icon. Added costumes beyond
  the vanilla slots are included.

- Reduced ISO preview preparation time: rendering starts as workers become ready,
  reuses warm workers and launches fewer renderers by default.

- ISO scanning no longer requires Wiimms tools when the built-in reader is
  available. Missed progress events and temporary connection failures recover
  automatically; unreadable ISOs produce an error or a partial-results warning.

- Fixed empty ISO scans waiting for unused thumbnail workers. Scanning now uses
  a compact square panel with the shine animation, less text and working cancellation.

- The scan card no longer looks like it crashed during the custom-content
  step. That step runs quietly for minutes at a time, so instead of counting
  how long nothing has happened it now says it is still working. Dropped the
  "ISO SCAN" label above the disc name.

- Redrew the import questions — the Slippi safety warning, the duplicate prompt
  and "What is this?" — so they match the rest of the app instead of using their
  own grey panels. Cancel now reads as the quiet option rather than looking like
  a third choice, Escape closes them, and the Slippi warning counts correctly
  when more than one costume in an archive is unsafe.

### Stages

- ISO stage variants now get rendered previews without building an ISO or
  launching Dolphin. Rescanning fills in missing previews for older imports.
  Fixed Pokémon Stadium's missing floor and platforms in the stage renderer.
  Fixed ISO extraction skipping variants with ordinary names inside stage folders.

- **Bulk stage screenshots are now rendered, not played.** The vault's stage
  screenshot button draws every selected variant with the same renderer, about
  a second each, so it no longer builds test ISOs, boots Dolphin, or needs a
  vanilla ISO and Slippi path at all. Shots appear as they finish, you can stop
  part-way and keep what is done, and each variant that cannot be drawn says
  why. Stages outside the six competitive ones have no camera yet and are shown
  as such.

### Costumes and portraits

- Retaking a costume’s portrait now keeps the new render on screen once you
  accept it, instead of showing the previous portrait again until the costume
  was reopened. Removed the caption above **Use it** / **Discard**.

- Fixed **"The selected costume does not match ..."** when replacing a
  vanilla slot with a mod whose colour that fighter never shipped — Bowser
  has only Normal, Red, Blue and Black, so `PlKpWh` and `PlKpYe` costumes
  were refused. Costume files are also matched regardless of their casing.

### Music

- Separated music listening controls from loop adjustments. Added pause/resume,
  seeking, volume and **Use playhead**; adjusting a loop no longer stops playback.

- Simplified Stage Music, Menu Music and loop-editor text.
- Development launches now update MexCLI automatically. Release packaging tests
  music import, preview and loop saving against the bundled helper before proceeding.

### Elsewhere

- Patreon status now just says **Not linked**. Replay-sharing prompts explain
  that you need to follow or join SSBM Nucleus on Patreon for free and link your account.

- Startup failures now save copyable error details with the app version and
  system information. Windows packaging checks the bundled native runtime
  without development tools on its search path.

- Removed the separate logs ZIP button. The yellow **Report a Bug** button
  opens the report form, which attaches logs automatically.

- Foreign SMD imports preserve small weighted body parts; Melee's hidden and
  parked mesh filter now requires an explicitly identified Melee source.
  DAE conversion verification excludes Blender's generated bone-display mesh.
- Artist revisions also preserve native mesh slot order and single-material
  grouping. Reordered or missing groups are rejected before they can shift
  costume visibility indices in-game.

- Model fitting returns drafts for per-model artist assessment. New artist
  revisions preserve authored mesh/weight changes, retain per-asset recipes and
  regenerate animation previews without automatic refitting. Every revision
  requires fresh independent visual review.

- Model fitting now supports optional DAE conversion, more source bone naming
  conventions, automatic orientation from named anatomy, and SMD texture
  companions. Multi-material SMDs retain separate export groups.
- Faster sampled animation checks preserve separate vertex weights and resolve
  numbered/shared fighter animation names. A repeatable model corpus benchmark
  reports latency and incomplete pose coverage separately from visual quality.

- Development preview: bounded multi-character model fitting accepts models or
  ZIPs, preserves named anatomy and material colors, compares cached poses
  against vanilla, and exports the chosen fit without rerigging. New diagnostics
  flag weight, head, torso and ground-reach issues; visual acceptance remains separate.
- Model exports preserve material-animation layout and restore required neutral
  blink tracks. Unsupported material-walk layouts report a repair requirement.

- Development preview: model matching ranks vanilla characters using shape,
  proportions and named source bones, and can propose a separate reposed working
  mesh. Pose adjustment and rigging remain experimental and require independent
  visual review across animation before native acceptance.
- Model import preserves scene instances/transforms and source bone weights
  through simplification. Corrected Zelda's vanilla model prefix.
- Development preview: external agents can use Randall MCP for model rigging,
  character and stage imports/installation, project builds, live editors,
  website downloads, menu/sound/extra management and Dolphin testing. Added
  isolated two-client netplay tests and paired replay reports. Native acceptance
  and a compatible public installer are still pending.
- Queued ISO exports retain the project selected when export was requested.

## 0.8.3 — 2026-09-09

A cleaner editing workflow throughout Nucleus, with Stage Creator,
non-tournament vanilla stage support, extras improvements, and Friends text
and global chat.

### Stage and skin editing

- **Stage Creator:** create reskins from vanilla stages or edit an existing
  stage skin with a live 3D preview, texture painting, recoloring, and animation
  playback. Save the result as a new vault mod with its own preview.
- Skin Creator and Stage Creator have a more compact workspace, resizable
  panels, a searchable texture browser, and improved texture zoom and panning.
- Edit material colors, opacity, shininess, and texture-blending colors.
  Palette adjustments can affect textures, materials, or both, with controls
  to reset your changes.
- **More Stages:** import and install skins for all 23 non-tournament vanilla
  stages. Replace the original stage skin, restore vanilla, or add the skin as
  a separate stage-select entry. The six tournament stages retain their
  alternate-stage workflow.

### Simpler menus and vault screens

- Costume and stage edit menus use compact actions and apply names, portraits,
  stock icons, and screenshots directly. Slippi status and retests update in
  place.
- **Portraits:** choose the active portrait from one grid, manage alternates,
  and retake portraits across characters in one batch. Retakes save both normal
  and HD portraits. Costume installs now use the portrait you selected.
- **Menus:** browse icon grids, backgrounds, doors, pause screens, percent
  fonts, and Ready / Go / Game graphics from one sidebar. Create or import mods
  directly from their category, with editing and card actions kept together.
- Menu mods and effects use the main **Import** button. When a file has more
  than one possible use, a compact choice dialog lets you choose its destination.
- Sound packs open immediately after creation and can be renamed in place.
  Vault browsing, sorting, folder actions, and Settings also receive layout
  and consistency improvements.

### Extras improvements

- **Live pictograms:** click a shape to edit just that part's colors and see
  the drawing update immediately. The game reference stays visible, with the
  selected part highlighted where mapped. A compact selector reaches
  overlapping parts and different phases.
- Related effects are grouped by move and recognizable parts, including Up-B
  startup and flight. Whole-effect recoloring and presets remain available.
- Added Fox's Up-B charging flames and wisps, plus separate controls for the
  rotating swirl in Samus's Screw Attack.
- **Image shines:** import a picture for Fox or Falco's reflector, including
  supported image shines from the website. Transparency is preserved, and
  flash and sparkle colors can be edited separately.
- Improved effect imports, saved-recipe editing, and Restore Vanilla behavior.
  Effects shared across large groups now say "Shared with many characters."

### Friends

- Send typed private messages to friends, with offline delivery, or join the
  global chat beside the player list.
- Patrons get profile borders.
- New profile privacy controls and fixes for connect codes claimed on another
  computer.

### Other improvements and fixes

- **Music loops:** stage and menu music have a waveform editor for choosing
  where the intro ends and previewing the transition into the repeating section.
- **Test in Game:** sharper previews that fill the panel, and Stop cancels an
  in-progress test build immediately.
- Replace a vanilla costume directly from its Install slot while retaining
  team assignments. Improved Falcon slot compatibility, Jigglypuff hats and
  cloth physics, and Kirby copy-costume colors.
- Fixed red Captain Falcon missing from Skin Creator after setup, and improved
  viewer startup errors and material animation playback.
- Upload now recognizes Discord sign-in.

Randall and the other unreleased features remain gated. This update does not
expand AI access.

## 0.8.2 — 2026-09-06

### Added
- Test in Game lets you play with controller port 1 until you stop: characters
  and costumes load on Battlefield, and stages load with Mario.
- Settings groups its existing cards into vertical categories, keeping edits
  and running operations when you switch sections. Help and updates live in
  General, Account in Files & setup, and HD portraits in Storage & backups.
  Tracker keeps a separate Cloud category. Cards stack without empty gaps
  beneath shorter neighbours.
- A mobile setup guide in Settings → Cloud vault explains Home Screen
  installation, phone pairing and replay upload progress.
- Paint Popo and Nana together in one preview, with labeled texture sets,
  separate undo histories and paired saves.
- Choose a data drive in Settings for Vault downloads, projects, build output
  and temporary files. Nucleus copies and verifies existing data on the next
  full launch and keeps the original folder for recovery.

### Fixed
- Settings no longer shows an empty Modding tab when AI Studio is disabled.
  Its optional setup card lives in Files & setup.
- Playable Test in Game waits for character select to finish initializing
  before selecting the fighter, preventing early menu-transition writes from
  being discarded. Loading and stage-select failures identify the failed step.
- Update checks retry after temporary connection failures and refresh when due
  after returning to the app or waking the computer. Manual checks and the
  update banner stay synchronized, and stable releases supersede their previews.
- Windows Test in Game shows a live video preview inside Nucleus, with an
  Open Dolphin window fallback. Its render window is left alone during startup.
- Test in Game reports Dolphin graphics startup errors promptly. Failed menu
  navigation cannot report PASS just because game memory is still advancing.
- Click a Vault costume or stage-variant card to edit it, without an extra
  hover pencil. Dragging still reorders; Enter or Space opens the focused card.
- Stats and Tourneys keep their chart layout after opening Settings; storage
  statistics no longer override their column sizes.
- Combos keeps its header controls in place while library details load, with
  Retry for failed details. Short sequences explain why sharing is unavailable,
  and invalid combo selections are rejected before starting an upload.
- Custom-character header icons, including Giga Bowser's, load with the required
  authentication. Repeating a completed Giga Bowser setup recognizes the installed
  character instead of asking you to run setup again.
- Stats shows its summary before rating history and other secondary data,
  reduces replay aggregation work, and keeps newer filter results protected
  from late responses. Failed loads offer Retry.
- Tourneys shows cached results and the first history page while older sets
  continue syncing. Brackets and replay playback load when opened, and
  outdated account or event requests cannot replace the current view.
- Ice Climbers animation lists include shared movement, attacks and damage
  motions, with Nana's own special-move overrides when available.
- Test in Game asks you to close an already-open Dolphin before building a
  test ISO. If Dolphin opens later, the waiting screen explains the pause
  without showing an empty preview or a stuck percentage.
- Friends keeps a full loading layout, prepares the first visible avatars and
  fades decoded pictures in over stable fallbacks. Profiles retain roster
  pictures, reuse recent details and offer Retry when details fail to load.
- The floating Import button stays anchored to the window when switching
  between Nucleus and Tracker instead of jumping with the page animation.
- Ice Climbers show Popo and Nana together in every costume preview, including
  when opening Nana, with synchronized animation and preserved custom partners.
- Viewer rendering avoids offscreen window presentation and redundant resizing
  on Windows. Mac and Linux wait for frame deadlines with immediate command
  wakeups, reducing polling and unnecessary delays between frames.
- Data location uses the Settings button/path styles, wraps long folders, and
  clearly separates pending moves, progress and errors.
- Combos prioritizes its first page, loads playback tools when opened, and
  avoids sorting full replay payloads before pagination. Failed loads offer
  Retry, and outdated requests cannot replace newer filter results.
- Fixed a preview startup error that prevented the desktop bridge from loading,
  causing Settings verification to report Unauthorized and native controls to fail.
- The Windows 3D preview now draws inside the app, so it clips and layers with
  panels and dialogs. Hidden previews pause, and slow frames cannot accumulate.
- Failed backend startup reports its actual error instead of opening every
  screen against a guessed backend address.
- The Windows development launcher checks dependencies and Vite readiness,
  reports launch failures, and preserves other running applications.
- Ice Climbers texture painting keeps separate Popo and Nana edits and saves
  both costume files together. Existing custom Nana partners are preserved.
- Friends no longer lets old requests overwrite newer actions or another
  account's state. Chat history paging retains messages with identical timestamps,
  and failed friend/profile actions report errors instead of looking successful.
- Temporary connect-code registration failures retry, so a signed-in user does
  not remain unfindable until restarting. Lobby Join can retry after its cooldown,
  and failed Accept/Leave sends preserve the action for retry.
- Patch downloads include authentication and report failed download checks with
  a retryable error instead of silently doing nothing.
- ISO verification distinguishes an invalid disc from a failed verification
  request, with Retry for unavailable verification.
- ISO export recovers missed completion events from artifact status. The exporter
  drains both output streams and reports timeout or pipe failures instead of hanging.
- Vault merges include effects, menu mods, and codes while preserving existing
  items. Backups read the active catalog and reject detected changes during copying.
- Short Vault edits preserve concurrent changes; unreadable catalogs fail without
  replacing their contents. Costume ZIP edits publish validated replacements atomically.
- Accepted restores recover their status after reconnecting or reopening Settings.
  An interrupted backend reports an uncertain restore instead of silently restarting it.
- File-serving, bundle, stage-package, and ISO output paths are confined to their
  intended locations. Preview audio, menu images, and door exports include authentication.
- ISO Save and Download select a specific completed export. Patch and bundle Play
  caches distinguish different content and ignore incomplete builds.
- Replay analysis retries failures and invalidates stale results. Tournament matching
  reads every replay page, resumes capped synchronization, and refreshes after rescans.
- Account token changes are validated and cancel subsequent cloud-upload work.
- Backend startup handles split port announcements. Viewer startup and portrait
  generation failures have bounded waits and clean up their owned workers.
- Setup progress recovers after reconnects, and duplicate starts are rejected.
- Costume exports retain G&W palettes; Stadium exports retain complete
  transformation sidecars. Packaged xdelta tools resolve consistently across platforms.
- Cold launch links wait for the renderer to accept them. Shutdown no longer uses
  process-name kill fallbacks. Update installation keeps its selected manifest and
  handles failed macOS opening and Linux single-instance handoff.
- Vault replacement restores now validate the backup and prepare the database
  before switching libraries, retaining the previous Vault for recovery.
  Backup downloads and restore uploads now include the required authentication.
- Restore progress accepts completion that arrives before the upload response.
- Fixed progress-socket connections with the pinned Flask version and restored
  token checks that a duplicate connection handler had bypassed.
- Failed queued imports can now retry, skip to the next item, or cancel the
  remaining queue.
- Fixed Skin Creator exports getting stuck because an old request's timer
  cleared a newer save or download.
- Cloud sync now reports metadata commit timeouts and keeps affected replays
  pending for retry instead of marking them backed up.
- Fixed Pokemon Stadium's variant list getting stuck loading on Windows when
  checking an existing vanilla variant. Name collisions now preserve both
  variants and their transformation skins.
- Fixed incremental replay rescans sometimes associating player identities
  and characters with the wrong replay.

### 🔒 Waiting

Built, but held out of 0.8.0 until each is proven end to end.

- **Share a build with a friend — and play it from the message.** Pick a vault
  Patch (an xdelta against the vanilla ISO), send it as a card, and your friend
  hits Play: the patch lands in their Vault → Patches, the ISO is built against
  their own vanilla copy, and Slippi launches. Also reachable as a
  `nucleus://play?build=…` link.
- **Sending a replay or combo to a friend.** Copy link works; handing one
  straight to a friend in chat is held back until a delivery that goes missing
  can explain itself.
- **Group chats.** The rooms exist, but the presence hub could not relay a
  message to them; fixed on the server, held here until one is seen to land.
- **Any emoji you like** (the patron perk). The curated palette sends for
  everyone.

## 0.8.0

### 🎁 Now free
- **Everything Tracker does on your PC is free.** The Stats suite, Watch Lite,
  and Watch with mods are no longer Patreon features — they open for everyone.
  Nothing that runs purely on your machine asks for an account at all.
- **Sharing a replay is free**, and no longer needs your library uploaded
  first: hit share on any game and Nucleus uploads that one game, then hands
  you the link. You do need to be signed in with Patreon for it — a **free
  ($0) account is enough**.
- What's still part of the $5 tier: **the phone app**, and the whole-library
  sync that fills it. That sync only ever pays off on a phone, so there's no
  longer any reason to push your whole library without one.

### ✨ New
- **Friends.** Tracker mode has a Friends tab: sign in with Discord, add
  friends by connect code, and see who's online and who's in game — the
  moment they're in one. Click a friend to open your conversation: preset
  messages, emotes and play invites live in a chat that keeps its history.
  Notifications fire for messages and friend requests only — never for someone
  just coming online. Completely free — no Patreon required.
- **A looking-for-games lobby.** List yourself for Singles or Doubles with a
  region you type yourself (share as much or as little as you like — it's
  remembered for next time). Singles listings show your Slippi rank; grab
  anyone's connect code with one click.
- **Put your best combo on your profile.** Pin any shared combo to your player
  card and it plays right there for anyone who opens it — no download, and it
  works even for people who have never seen that replay. Pinning needs the
  vault (a free Patreon account is enough); watching is free for everyone.
- **A heads-up before your first share link.** The first time you share a
  replay, Nucleus says plainly what that means: the replay and its thumbnail
  go to ssbmnucleus.net, anyone with the link can watch it without an account,
  and the link is permanent. Confirm once and it won't ask again.
- **Share sheet on replays and combos.** The share button mints the permanent
  ssbmnucleus.net link and copies it — for a game or for one combo.

### 🔧 Fixed
- **Friends tells you when it can't reach the network.** A dropped connection
  used to look exactly like being online, with nothing but an unlit dot to say
  otherwise — so you could sit there invisible to everyone, wondering why
  nobody was ever on. It now says so plainly, and says what to check.
- **Connecting to the friends network on a fresh Windows install.** The
  handshake verified against the machine certificate store, which on some
  machines is missing the issuer it needs; presence would silently never
  connect while everything else worked. It now trusts the same bundle the rest
  of the app uses.
- **Opening the Friends tab no longer flashes the signed-in-out page**, and
  friend requests show up in seconds instead of up to a minute.
- **Cloud combo refresh no longer restarts from scratch.** The one-time
  cloud repair that follows a combo re-scan now remembers how far it got:
  if a batch fails partway (bad connection, busy server), the next attempt
  continues from that point instead of re-sending the whole library. Big
  libraries previously re-sent everything on every retry, which could hammer
  the sync service for hours.
- **Texture-pack installs on a clean machine.** A hashing dependency was only
  ever present by accident on the development PC; every other install shipped
  without it and would have failed on the first install.

## 0.7.2

### ✨ New
- **The cloud vault is live for patrons.** The feature the download page has
  been describing finally exists in the shipped app: in Tracker mode, open
  Settings → **Cloud vault** to pair your phone (QR code), push your replay
  library, and browse it at tracker.ssbmnucleus.net. Link Patreon in the
  Account section first — the card explains the rest. Automatic processing
  (index → combos → sync) works in shipped builds too.
- **Report bugs from Settings.** Settings → Bug Report: describe what broke
  and hit Send — your logs come along automatically (usernames and tokens are
  scrubbed first) and the report goes privately to the developer, not to the
  public Discord. If you're on an old version the form asks you to update
  first, since your bug may already be fixed.
- **You'll know when an update drops.** The app now checks for releases in
  the background: a gold dot appears on the Settings tab and a one-time
  banner offers to take you to the updater — no more clicking "Check for
  Updates" to find out.

### 🔧 Fixed
- **The Windows build pipeline broke on the frontend rename** — fixed before
  it could bite a release.
- The installer no longer ships source maps.
- Large internal reorganization (backend packages, frontend service layer,
  one release-gate table) — no user-visible changes, a much cleaner base.

## 0.7.1

### ✨ New
- **Share links in Tracker mode.** Every synced replay — and every combo big
  enough to have a public page — now has a Share button that mints its
  permanent public link (the same pages the mobile vault shares), complete
  with a preview thumbnail for Discord embeds. Games that haven't synced yet
  don't show the button; sync first.
- **The vault keeps itself fresh.** Automatic processing (index → combos →
  sync) now runs every 10 minutes while Nucleus is open, not just at launch —
  tonight's games are there when you switch to Tracker mode, without a
  restart.

### 🐛 Fixed
- **Closing the app no longer truncates a saving ISO.** Exported ISOs are now
  saved through a native "Save As" dialog with a safe copy that lands complete
  or not at all — and quitting the app waits for any in-flight export, save,
  or download to finish before the backend exits. Previously, closing the
  window seconds after clicking Download could cut the 1.5 GB copy short, and
  the partial ISO would boot to a black screen in Dolphin.
- **Falcon costumes are neutralized again in installed builds.** The
  install-time Falcon neutralizer (added in 0.7.0 to kill per-color Slippi
  desyncs) looked for its reference skeleton in a folder that packaged builds
  ship empty, so it silently skipped every install outside a dev checkout. It
  now resolves the reference from the tables derived from your own ISO.
- **Downloaded effect colors now actually install.** Color effects
  downloaded from the website (lasers, side-B trails, shines and friends)
  used to report "installed" while leaving the game untouched — the
  downloaded file's colors were never read. Nucleus now reads the colors out
  of the downloaded mod and installs them through the same system as effects
  created in the app. Already-imported effects heal automatically the next
  time you install them or export an ISO. (Image-based shines — the ones
  with a picture inside the hexagon — are a different kind of mod and still
  aren't supported; they now say so instead of pretending.)
- **Effect thumbnails show up in the Upload page.** Downloaded effects'
  preview images pointed at a folder that doesn't exist, so their cards in
  the publish flow rendered without a picture.

## 0.7.0

### ✨ New
- **SSBM Nucleus on Linux.** The whole app ships as an AppImage: vault,
  installs, ISO export, Slippi integration, CSP rendering, HD texture packs —
  validated end to end on real hardware. In-app auto-updates work on Linux
  from this release forward.
- **SSBM Nucleus on macOS.** Apple Silicon Macs get a signed DMG with the
  same feature set: vault, installs, ISO export, Slippi integration, CSP
  rendering and HD texture packs — validated end to end on real hardware.
  (The build is Apple Silicon only; Intel Macs aren't supported.)
- **Tracker mode.** Nucleus gets a sibling mode for your replays — click the
  logo to switch. Browse and filter every Slippi replay you've ever played,
  search every combo you've landed, and pull your bracket history from
  start.gg — all free. Watching replays (with your installed mods, or
  instantly in Watch Lite) and the full Stats suite are for Patreon
  supporters: Tracker mode is the supporter project that funds Nucleus, and
  Nucleus itself stays free, forever.
- **Stats time machine.** The Stats tab has adjustable start and end dates,
  so you can scope every chart to a season, a year, or last week.
- **Sort your skins and stages.** The vault's character and stage pages have
  a sort row: A–Z, date added, and (for skins) costume color — ascending or
  descending. Your own drag-arranged order is the "Custom" sort and stays the
  default; other sorts are view-only, so switching back to Custom always
  brings your arrangement back untouched.
- **Gecko codes.** A new **Codes** button on the Install tab manages the
  codes in your build: apply, disable, or remove per build, then export the
  ISO to play with them. Your code vault comes pre-loaded with the community
  library (UCF, Better Camera, Unlock Everything, and 46 more) in collapsible
  groups, and **+ Paste codes** takes anything — raw hex, an INI block, or a
  loose forum copy-paste — and figures it out. One click on **Add m-ex
  defaults** stages the full stock-MexManager code set (Skip Memcard Prompt,
  Unlock Everything, Neutral Spawn, …) that Nucleus builds never had. The
  manager also shows the codes your Slippi Dolphin injects at launch, so the
  full picture of what runs in-game is finally in one place.

### 🚀 Improvements
- **First-time setup is faster — Giga Bowser now sets himself up on demand.**
  Setup used to render his portraits, recolored costumes and stock icons before
  it would finish, which added minutes for a character most people never open.
  He now waits in Custom Characters as a greyed-out card; click him and he
  builds right there, showing progress on the card, then behaves like any other
  custom character.

### 🐛 Fixed
- **Captain Falcon skins no longer desync online.** Falcon is the one
  character whose vanilla skeleton genuinely differs per color slot, so any
  skin built on a non-neutral color could desync on Slippi netplay — and the
  safety check couldn't catch it. Nucleus now normalizes every Falcon skin to
  the neutral color as it's installed: same look, netplay-safe skeleton. Your
  vault files are never modified — only the copy that goes into the build.
- **Watch Lite now shows Nana.** Ice Climbers games rendered only Popo — the
  replay parser never read the follower data Slippi records for Nana, so she
  simply didn't exist in the in-browser player. She now fights alongside Popo
  in every Watch Lite clip (and disappears correctly while she's KO'd), on
  desktop and mobile.
- **Portraits no longer come out full of holes on some imported skins.** A
  skin that re-exports with the translucent-pass flag set on its root bone
  had chunks cut clean out of its portrait — cape, face and tunic all
  perforated (reported on Skull Kid Link). The low-poly meshes Nucleus hides
  behind the visible ones stopped being safely hidden and started deleting
  real geometry instead. Nucleus now corrects that flag while rendering the
  portrait; your costume file and the ISO it builds are never touched.
- **"Fix" on a Slippi-unsafe skin actually fixes it now.** Clicking Fix could
  come back reporting success while leaving the costume byte-for-byte
  unchanged — and a skin whose file was already correctly named was never
  checked at all. Both are corrected, and a check that can't run now says so
  instead of quietly labelling the skin unsafe: the old behaviour offered a Fix
  that had nothing to fix, so clicking it did nothing and reported nothing.
  Costumes marked unsafe by a failed check are worth retesting.
- **Duplicate Slippi-fix code no longer piles up.** Every export quietly
  re-added the required "Skip Slippi SSS" code instead of noticing it was
  already there — long-lived projects had accumulated a dozen copies. New
  exports add it once; opening the code manager and hitting Apply cleans up
  existing duplicates.
- **Saving texture edits on some third-party skins no longer hangs.**
  Painting or importing textures onto certain imported models (big
  palette-format textures with color-rich art) could freeze the 3D viewer for
  minutes and make Save to Vault time out. The palette encoder is orders of
  magnitude faster now, and if the viewer ever does stall, the editor says so
  instead of silently timing out.
- **Kirby stock icons stop wearing every copy ability at once.** Generating a
  stock icon for a heavily-modified Kirby costume could render his stone and
  copy-hat models stacked on top of him. The stock render now hides the same
  prop meshes the CSP render always has.
- **CSS and SSS backgrounds coexist.** Importing a background for one select
  screen looked like it removed the other's — it never did, but the Install
  page showed them sharing one "Currently in MEX" slot. Each screen now
  tracks its own background, each vault page lists only its own kind, and a
  pack containing both menu files extracts the one for the screen you
  imported it from.
- **The build title on the Install page is no longer editable in place** —
  click the banner to edit everything in one spot instead of two.

## 0.6.4

### ✨ New
- **Add many songs at once.** Stage Music and Menu Music now take a
  multi-file selection — pick every song in one go instead of one file per
  click. Each song shows up in the list as it converts, and if a file won't
  convert the rest still land, with a summary naming what failed and why.

### 🐛 Fixed
- **Added songs actually play.** Adding a song to Menu Music or Stage Music
  put "All-Star Rest Area" in the playlist instead of the uploaded track.
  The upload itself was fine — the playlist just pointed at the wrong song.
  Re-adding your song (or picking it from the existing list) now works.

## 0.6.3

### ✨ New
- Costume drag-reorder is instant (was ~45s).
- MP3, OGG, M4A and FLAC work in music and sound slots.
- New animated logo and hi-res app icon.
- Click anywhere on a costume card to open it.
- Credits & Licenses panel in Settings.
- **Upgrading from 0.6.2 runs first-time setup once more.** The download no
  longer contains any Nintendo game data — Nucleus now pulls what it needs
  (fighter data and the retail costume models used as portrait references)
  straight from your own copy of the game. One extra setup pass, then it's
  business as usual.

### 🖼️ CSP improvements
- Lighting retuned to match vanilla (7 characters).
- Game & Watch gets his drop shadow back.
- Ice Climbers portraits include Nana.
- Bulk portrait retakes no longer come back blank.
- Jigglypuff and Kirby stock icons use the whole body.

### 🐛 Fixed
- Imported Jigglypuff costumes keep their hats.
- Uploaded songs loop; corrupt files rejected up front.
- Failed sound edits roll back cleanly.
- Accented mod names no longer break HD portraits.
- Clearing the vault clears its database too.
- "Skip" on a duplicate now works for stages, patches and effects, and reports
  what it skipped.
- Test in Game gets past Melee's save-data prompt.
- Screenshots capture the game, not the emulator or your desktop.
- Stuck screenshot batches stop early and say why.
- Packaged builds show the right icon.
- Modals no longer open under the header.
- Assorted import fixes for custom characters, stages, sound banks and
  playlists.

## 0.6.2

- **Mr. Game & Watch color creator** — G&W can finally have custom colors:
  "Create New Color" on his character page makes fill/outline color mods, and
  added color slots stay correct through add, remove, and reorder.
- **Duplicate-detection fix** — vault entries whose stored zip was deleted no
  longer "ghost-block" re-importing the same mod.
- **Giga Bowser stock icon** — the generated stock icon now crops around the
  face correctly.
- **Upload page polish** — the review step previews the post exactly as the
  website will show it, and "Upload another mod" resets the form cleanly.

## 0.6.1

- **Uploading fix** — publishing from the Upload tab to ssbmnucleus.net now
  works.
- **Stage music improvements** — stage and menu music are edited as weighted
  playlists.

## 0.6.0

### ✨ New
- **Classic mexTool character packages import directly as custom characters.**
  The `fighter.yml` package format most community fighters ship in — Shadow,
  Deoxys, Slippy, and hundreds of others — can now be dropped straight into
  the import button. The package is converted on the fly: costumes, CSS icon,
  sound bank, announcer call, victory theme, and the character's embedded
  move-logic tables (specials, taunts) all carry over. Packages nested inside
  a post's outer zip are found automatically, the best icon art shipped
  alongside the package is harvested (or one is generated from the first
  costume's portrait so the roster never shows a blank slot), and team-battle
  costume slots authored against a dev build are clamped so team mode can't
  break.
- **Vanilla-stage mods import as new custom stages.** A raw stage file for any
  non-tournament stage — Green Greens, Peach's Castle, Big Blue, Temple,
  Onett, and the rest — can now be dropped straight into the import button (or
  added from the website). Instead of replacing the original stage, the mod is
  added as a brand-new stage with its own stage-select entry, carrying the
  real stage's icon, music, sound effects, and stage logic (hazards, moving
  platforms, Banzai Bills...). The six tournament-legal stages still import as
  stage skins, exactly as before.
- **Sign in with your ssbmnucleus.net account.** The new Settings › Account
  card signs into the same community account used on the website (username or
  email), shows your avatar, and keeps you signed in between sessions. One
  account now works in both places.
- **Upload tab: build a website post from your vault.** A three-step flow for
  packaging mods for ssbmnucleus.net: pick mods straight from your vault (or
  drag in any files), fill in post details with category options derived from
  what you selected, and review the finished post. Actually publishing to the
  site goes live in an upcoming update — for now the flow is a full offline
  preview.
- **Menu music playlist editor.** The music button on the Fighters, Stages,
  and Menus screens now also edits the project-wide menu playlist — add any
  songs you like and weight how often each plays (vanilla is two songs at
  75%/25%).
- **Shield texture extras.** A new kind of effect mod that replaces the
  shield-bubble texture itself. Shield color still comes from the engine, so
  one texture mod restyles every player's shield without touching the tints.
- **Model Studio: real skin weights and a rig check.** AI-generated models are
  now rigged with Blender's bone-heat solver for much better deformation, and
  a rig-quality gate flags bad rigs before you waste time exporting them.

### 🚀 Improvements
- **The app now scales to your display.** The UI was designed on a 1440p
  monitor and looked off elsewhere; the window now picks a zoom factor from
  your display's resolution, and re-adapts when you drag it to another
  monitor. The embedded 3D viewers and the in-app Dolphin window stay
  pixel-aligned at every zoom level.
- **Vault layout polish.** The Stages home is a honeycomb of hexagons instead
  of a plain grid, all four mode homes line up at the same height, the
  character grid fills the page with bigger icons, and Upload-page costume
  rows show each costume's slot color as a named dot.
- **Settings page stability.** Sections live in fixed columns so expanding one
  card no longer reshuffles the whole page, and the danger zone is clearly
  marked.

### 🐛 Fixes
- **Big zip imports no longer silently drop most of their files.** A zip
  containing other archives (a whole character pack, an overnight batch)
  used to import only the loose files at the top level and ignore everything
  nested — now inner archives are unpacked two levels deep, with a summary of
  what was imported, auto-fixed, and skipped. Also fixed in the same pass:
  `.7z` archives import instead of erroring, "skip duplicates" actually skips
  for stages/patches/effects, and a file that tripped two confirmation
  dialogs at once (e.g. Slippi fix + duplicate) imported instead of silently
  failing.
- **Ice Climbers costumes from the website import correctly.** Website
  exports pair Popo and Nana in non-vanilla color combinations (say, Green
  Popo with Aqua Nana), which the importer refused to match up — a zip with
  exactly one of each now pairs them regardless of color.
- **Character detection works on more files.** The DAT parser misread any
  file that contains reference nodes, which silently defeated content-based
  character and color detection for those imports.
- **Patch files no longer balloon on rebuilt ISOs.** Creating an xdelta patch
  against a rebuilt ISO could degenerate to nearly the size of the full
  image; patches are now created with a full-image search window.
- **Hand-edited recolors render clean portraits again.** A re-exported skin
  that dropped a couple of model parts could defeat low-poly hiding, drawing
  the low-detail mesh on top of its CSP.

## 0.5.2

### 🐛 Fixes
- **m-ex builds no longer crash on the stage-select screen with current
  Slippi.** Slippi's October 2025 update made m-ex ISOs require the "Skip
  Slippi SSS" gecko code — without it, the game crashed the moment you opened
  the stage-select screen. Every exported ISO now bakes this code in
  automatically, so there's nothing to set up by hand.
- **Pokemon Stadium alternate stages no longer crash on load.** Dynamic
  Alternate Stage variants for Pokemon Stadium could crash the game the instant
  the stage loaded, depending on your Melee save's language — Pokemon Stadium
  is the one stage whose file the disc loads differently for English vs.
  Japanese saves, and a variant was only ever packed for one of them. Exported
  ISOs now include every Stadium alternate for both, so they load no matter
  which language your save uses. Existing projects fix themselves on the next
  export.
- **Effect recolors (Extras) now work reliably on any install.** Extras that
  recolor a texture — Mario's coins, Fox/Falco's Firefox charge fire, Bowser's
  fire breath, and others — could fail with a "no vanilla reference" error, and
  installing one effect mod on top of another could silently keep the old
  colors for some layers ("N layers could not be safely written"). The app now
  pulls the small reference files it needs straight from your saved vanilla
  ISO, so these installs apply cleanly everywhere.

### ✨ New
- **Bowser "Fire Breath Texture" extra.** With a recolored fire breath, the
  flames landing on the stage stayed orange, because sustained ground fire is
  drawn from a texture the color mod didn't touch. The new texture recolor
  brings the flame body itself in line with your color, so Bowser's fire is one
  consistent color from breath to ground.

### 🚀 Improvements
- **Settings › Updates polish.** The update indicator is now the same hexagon
  loader used throughout the rest of the app, and it holds its position instead
  of shifting when an update is found or while one downloads.

## 0.5.1

### 🐛 Fixes
- **Extras install no longer fails with "No module named 'ptcl_parse'"** in the
  installed app — the offset-relocation module was imported dynamically and
  never got bundled into the packaged backend, so any extra whose install hit
  the relocation guard (e.g. Bowser's Fire Breath on an already-modified
  effect file) errored out.
- **Installing an extra on top of another one now works.** The offset-safety
  guard only accepted untouched vanilla bytes, so a second install over a
  previous mod (or re-installing an edited mod, or restore-vanilla) silently
  skipped most layers. The guard now proves the write location structurally
  (neighborhood context + particle-bank identity) instead of by vanilla color
  value.
- **Fox/Falco Firefox tip and body colors no longer get stuck** — their
  matrix-format layers matched only the vanilla color, so they could be
  recolored exactly once and never restored.
- **The install page's "Currently in MEX" preview shows the actually-installed
  colors** — it previously fell back to a hardcoded white/blue pictogram for
  the fan-out effect extras.
- **Extras installs are atomic** — patches are applied to an isolated copy and
  swapped in only after every layer succeeded, so a mid-install failure can't
  leave a half-patched effect file.
- Skipped layers (unrecognizable file layout) are now reported to the user
  instead of the install silently claiming success.

## 0.5.0

### ✨ New
- **Recolor nearly every character's in-game effects.** The Extras system now
  covers the whole cast with 55 effect mods: lasers, Shine, and Firefox
  (Fox/Falco — including the charge-phase fire), Falcon Punch/Kick/Raptor
  Boost, Mario & Doc fireballs/cape/tornado/coins, Luigi, Samus screw
  attack/missiles/charge shot, Ness PSI/PK Thunder/PK Fire, Pikachu & Pichu
  thunder and jolts, Mewtwo, Zelda & Sheik, Bowser's fire breath, Jigglypuff's
  sing notes, Ganondorf's warlock/wizard's foot/gerudo, Ice Climbers,
  Link & Young Link spin attacks, Kirby stone + five copy-ability recolors,
  Marth/Roy/Link sword trails, and cast-shared common fire/flash/electric.
  Every mod was verified in-game frame-by-frame.
- **Redesigned extras editor.** Simple mode recolors the whole effect with one
  picker while preserving each layer's brightness; Advanced mode shows a card
  per effect element (Main Colors, Trail, Dots, ...) with in-game-cropped
  pictograms — no more cryptic offset names. One preset row, clickable color
  swatches, and live previews that match what actually renders in game.
- **Fox and Falco laser mods can now recolor the beam's white center line.**
  The laser editor gained "Center Line" and "Center Tip" pickers (the preview's
  center line — previously always white — now follows your color). Existing
  saved laser mods keep their behavior: the line stays vanilla white unless
  you set it.
- **Bulk CSP generation** — regenerate portraits for every costume of a
  character in one click.
- **Wiki overhaul: 7 new pages** covering previously undocumented features
  (Custom Characters, Custom Stages, Menus & Select Screen Mods, Sound Mods,
  Skin Creator, Test In Game, ISO Scanning), plus stale pages brought up to
  date with current behavior.
- **Boot-time setup health check.** The app now validates your saved vanilla
  ISO path on startup (exists, right size, GALE01 header) and shows a
  dismissable "re-run setup" notice if something's off.

### 🚀 Improvements
- **The vault now runs on a real database.** The vault index (costumes, stages,
  custom content, bundles) moved from the single `storage/metadata.json` blob
  to SQLite (`storage/vault.db`) — concurrent writes are safe across processes,
  and it lays the groundwork to eliminate list-position ordering bugs. Migrated
  automatically on first launch with a backup and a round-trip-validation check
  (falling back to JSON if anything looks wrong); `metadata.json` is kept in
  sync as a live backup and remains the portable format for vault
  backups/exports. Set `NUCLEUS_VAULT_DB=0` to stay on JSON. See
  `docs/VAULT_SQLITE_MIGRATION.md`.
- **Much faster portrait generation.** Headless CSP renders go through a
  persistent worker pool instead of spawning a fresh renderer per portrait —
  around 9.5x faster on batch renders, byte-identical output.
- The skin creator's costume-select step now renders as a normal in-app page
  under the header instead of a fullscreen takeover.

### 🐛 Fixes
- **Custom Firefox/Firebird mods now apply ALL their layers when installed.**
  Newer up-B color layers (small trail, dots, charge lines, flare) were
  silently skipped during install/export when the app's dynamic offset
  detection was active — mods saved with those colors only partially applied.
- **CSP/portrait generation no longer steals your keyboard focus.** Every
  headless render (generating CSPs, stock icons, HD portraits, the skin-lab
  viewer) used to yank the foreground away from whatever you were typing in —
  making the app unusable for writing AI prompts while portraits generated.
  The renderer's internal OpenGL window force-focused itself on creation; it
  is now blocked from activating at all (with an instant hand-back safety net),
  and the full CSP regression suite confirms renders are pixel-identical.
- **Sword trail extras (Marth, Roy, Link, Young Link) now recolor the trail
  correctly.** The editor previously offered three colors (Main / Secondary /
  Edge), but the game's trail is actually a two-color ribbon — one color along
  each edge of the arc, fading out toward the tail — and two of the old
  "color" bytes were really the trail's transparency settings, so custom
  trails could come out with a reversed fade and mostly-wrong colors
  (vanilla Marth's trail is cyan-to-white, not red/yellow/white). The editor
  now has Inner Edge / Outer Edge pickers and the preview matches what
  actually renders in game. Verified frame-by-frame in-game on Marth.
- **The character page's "Available to Import" list now matches the vault's
  order.** Costumes you filed into a folder (e.g. an "Animelee" folder) were
  grouped together in the vault but showed up scattered in raw import-order on
  the character page, so the two screens disagreed. The import list now orders
  costumes exactly like the vault — folder members grouped where the folder
  sits — just as a flat list, without the folder headers. Ordering only; no
  costumes are added, removed, or changed on disk.
- **Mr. Game & Watch portraits and stock icons recolor correctly.** Team-color
  and custom G&W costumes get his signature outline rebuilt in the portrait
  pipeline (it used to project as a gray blob), and his stock icons are
  recolored from the vanilla icon instead of rendered.
- **Some imported costumes no longer render with flat-grey armor or
  near-black bodies in portraits.** A color-mixing operation (RGB_MASK) in the
  CSP shader was implemented wrong; costumes using it (e.g. Marth "Lyn",
  some Mario imports) now match the game. Re-render CSPs to refresh existing
  portraits.
- **Reordering Ice Climbers costumes no longer desyncs Popo and Nana** — and
  reordering Peach no longer silently corrupts Nana's costume order (the
  pairing logic pointed at the wrong character slot).
- **Exported ISOs are always valid even if a Stadium stage folder still has
  legacy `.usd` alt files** — they're healed to `.dat` names at ISO pack time
  so the in-game alt loader accepts them.
- **Bundle/patch export fixes** for modded-vanilla content: Red Falcon,
  Fox's blaster, Pichu multi-slot costumes, and Ice Climbers costumes with a
  modded Nana.
- Fixed a race that could briefly leave the vault index partially written
  during imports.

### ⚙️ Internal
- Added a backend pytest suite + GitHub Actions CI that runs it.
- Docs audit (ARCHITECTURE/API_REFERENCE now cover all blueprints and hooks;
  stale claims removed; `docs/DOCUMENTATION.md` defines the doc tiers and ship
  checklist) and a dead-code sweep (17 finished one-off probe scripts, orphan
  component, 93 tracked debug PNGs).
- One-shot release script (`scripts/build/release.bat`): tests → build → CSP
  regression → tag → publish to R2 + GitHub.

## 0.4.3

### 🐛 Fixes
- **Character-select portraits render imported costumes correctly.** Costumes whose
  eyes were drawn black/empty (Sonic, Wario and similar imports) now composite their
  eye textures properly, and replaced-model costumes no longer show low-poly geometry
  poking through. Regenerate CSPs to refresh existing portraits.
- **Costume accessories show up in portraits.** Attached hats and hair now sit on the
  model — e.g. Jigglypuff's nurse hat and the Falco-slot's long hair.
- **Pokémon Stadium custom stages no longer crash on boot** (caused by legacy
  alt-file extensions).
- **Reordering DAS stage variants no longer fails** with "Invalid fromIndex or
  toIndex" when an on-disk variant wasn't in the vault metadata.

### 🚀 Improvements
- **Fox and Falco's blaster renders as the real 3D model in portraits.**
- **Faster texture-pack exports.** HD portraits now render in parallel, sized to your
  machine's CPU, instead of one at a time.
- **Automatic Animelee detection** when organizing the vault.
- HD portraits are cached for bundle/patch exports, so repeat exports are instant.

### 🔧 Changes
- Stage and character names are hidden in the grids for a cleaner look.
- Bug-report zips no longer count Dolphin distribution files as Slippi logs.
- More robust Dolphin controller-pipe connection during in-game tests.

## 0.4.2

### 🐛 Fixes
- **Character select portraits render alt costumes correctly.** Recolor/alt
  costumes were drawn with the default costume's low-poly mask, so accessories
  vanished or low-poly geometry poked through — Pikachu's blue/green hats were
  missing and the red cap showed an artifact, Pichu's backpack/cheeks were wrong,
  and Peach's Daisy sleeves were blocky. Each costume now uses its own visibility
  data. Regenerate CSPs to refresh existing portraits.
- **Jigglypuff's costume hats now show up in portraits.** Hats that ship as a
  separate model are spliced into the render and follow the posed head.
- **Merging a vault backup no longer corrupts custom characters you already have.**
  A conflicting item is now kept entirely as-is — the backup's copy of it (and any
  stray extra files) is skipped — instead of leaking files into your version. The
  merge also shows a report of what was added vs. kept.

### 🚀 Improvements
- **Vault restore now shows live progress.** Importing a vault backup displays an
  upload bar and then a per-file extract/merge status instead of an indefinite
  wait with no feedback.
- CSP rendering uses two-sided lighting so back-facing surfaces no longer go dark.

### 🔧 Changes
- Stages imported without a bundled screenshot no longer boot Dolphin to capture
  one during import. Use the bulk DAS "capture screenshots" flow instead.

## 0.4.1

### 🐛 Fixes
- **Ice Climbers no longer crash in Classic mode and online.** Nana's intro/result
  demo animations were exported empty, which made her T-pose on the VS banner and
  crash the game when starting a 1P or netplay match. Existing projects are repaired
  automatically on the next export.
- **Imported Jigglypuff costumes no longer crash the game.** The importer grabbed
  Jigglypuff's hat model (1 joint) instead of the body (50 joints), which crashed on
  load. Re-import affected Puff skins to fix existing ones.

## 0.4.0

The big update is finally here.

### ✨ New features
- **In-app updater** — future versions update from inside the app (Settings → Updates)
- **In-game testing** — test skins in game directly from the app
- **Stage screenshots** — capture clean in-game previews for stages
- **Custom characters & stages** — import, manage, and install them
- **Menu mods** — CSS + grid editor, SSS + grid editor, and HUD
- **Game banner editing**
- **Sound mods & stage music**
- **ISO scan** — pull every skin / stage / custom character / custom stage from any
  ISO into your vault (skips what you already have)
- **Start a project from a vanilla Melee patch** in your vault (Animelee, etc.)
- **Pose manager** improvements
- **Experimental stock-icon generator** (still janky)

### 🚀 Improvements
- Better loading screens and feedback
- Faster batch skin installation
- Better mod importing & project management
- **Exporting**: improved CSP compression, automated texture-pack scanning, and
  create/launch xdelta patches inside the app

### 🐛 Bug fixes
- Pokémon Stadium should finally be fixed
- Ice Climbers fixes
- Red Falcon fixes
- Kirby and Game & Watch actually work now

### ⚠️ Known issues
- Non-default Captain Falcon skins desync
- Extras still need work

### 🔜 Coming next
Trailer · guide · more bug fixes · better console support · website improvements ·
more mod-creation tools · and more :)

**Download:** https://ssbmnucleus.net/download
