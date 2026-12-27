# 8. Tracker

Click **Tracker** in the switch under the name in the top left. It indexes your Slippi replays for playback, combos and stats. All of that is free and local.

![Tracker mode](../img/08-tracker-home.png)

On **Replays**, scan for games and add any other connect codes you play under.

All of it goes to your phone too — see [Nucleus on your phone](#nucleus-on-your-phone) at the end of this chapter.

## Replays

Open **Settings → Tracker → Replays** to see where Tracker looks for `.slp` files and compressed `.slpz` ones. The Slippi Launcher folder is
picked up automatically (Nucleus Unlocked saves its replays there too), and any folder you previously chose carries over.
If you choose a replay folder in Nucleus Unlocked's own settings (**Game → Replays**), Tracker lists it as
**Nucleus Unlocked (chosen folder)** and scans it, month folders included, also when you chose it in a game you
started outside Nucleus. A chosen folder on a drive that is not
plugged in drops out of the list quietly and comes back with the drive.
Use **Add folder…** for other folders. Tracker reads their subfolders too. Separate copies of a replay count
as separate games.

A folder with indexed games shows **Missing** if it disappears or a scan finds no replays in it. Tracker keeps
those games. When you remove a folder you added, choose **Keep games** to leave its history in Tracker or
**Forget games** to remove its games, combos, and related history. Your replay files stay on disk. If another
listed folder also includes the files, Tracker can add them again on a future scan.

If Tracker has trouble reading a folder or replay file while scanning, a warning appears in Settings and on
the Replays page.

Search your games by character, opponent, stage, replay date (UTC) and result, then click one. For online games
with no player names in the replay metadata, Tracker reads names and connect codes from the start of the game.

Games with no connect codes appear as **Offline**, with the port and character for each player
(for example, **P2 Falco vs P4 Marth**). Choose **Any result → Offline** to see just those games.
Either character filter can match any offline port. Check **Unknown date** for games with no recorded date.
You can watch them and use them in Combo Video. Click your character in the row to say which player you were:
the game then shows your win or loss, and Nucleus offers to mark your other offline games with that character.
Marked games count in Stats under **Offline**. To mark many at once, ask Randall: "mark all the blue Falco games today as me".
Offline games stay out of opponent history.

Games against a CPU and games you played alone, such as Training, are hidden. Turn on **Show CPU and practice games** in the filters to list them, here and in the Combo Video pickers. Tracker remembers your choice.

![The Replays list](../img/08-replays.png)

**Lite** plays it in the app as a 2D view, no Dolphin: play, seek, jump between conversions, save a GIF.
Each player's percent, stock icons and series emblem sit in their port's place along the bottom, drawn with the game's own digits (read from your Melee disc) and coloured by damage as in the game.
Under the controllers, **Combos & kills** lists the game's combos and lost stocks in play order (doubles and free-for-all list the lost stocks); click one to jump there.
To save only part of the game, click **Start** and **End** beside the scrubber (or press **I** and **O**) at the two moments, or drag along the conversion strip, then **Export section GIF**. While the playhead is inside the section, playback loops it; **✕** clears it.

![Lite playback](../img/08-watch-lite.png)

**Watch** plays the real replay in Dolphin with Vault skins of your choice on each player and a stage variant, and can record it. On Windows, Dolphin shows inside the app. When you watch without recording, click or drag the seek bar under the game to jump to another point.
**▶ MU** opens a start page for watching the replay in Nucleus Unlocked with your clean Melee disc.
On clients that support **Speed**, choose **1x**, **0.5x**, **0.25x**, **0.2x** or **0.1x**, then click
**Start**. Tracker remembers your last choice. Older clients show only **Start**.

## Combos

Combos found in your replays. Filter by character, opponent, move count and damage, or **Kills only**. Multiple hits from one move count as one move. Sort by **Best** for the ones to put in a combo video, each with a short reason. A long combo's moves scroll sideways inside its row: use the mouse wheel over them, drag them, or swipe on a trackpad.

Tracker keeps follow-ups together through hitstun, tumble, knockdowns, techs, shield stun, and grabs or throws. A sustained return to control or a counterattack starts a separate exchange. Use **Analyze now** to apply the updated detection to previously analyzed replays. Existing results stay available as games are reanalyzed.

![The Combos page](../img/08-combos.png)

## Combo Video

Open **Tracker → Combo Video**. Click **Add combo** to search your combos and both players’ offline combos, or choose **Replay ranges** and enter the first and last frames to keep. Point at a result to watch it in the light preview beside the list, then click **Add to timeline**, or **Add to bin** to keep it for later. The search remembers its filters until you leave the page. Clips in the bin have **+ Timeline**.

Drag clips into order. Select a clip to trim its in and out frames, duplicate it, or remove it. The preview follows the trim controls. At a cut, choose **Fade through black** to soften the transition. Fades keep the same total length.

In the **Music** lane, pick or add a song. The offset skips the start of the song. Set the volume and how many seconds the music should fade before the video ends. Play or scrub through the whole edit in the preview.

Select a clip and click **Render this clip** to record just that clip. The preview then plays its real footage while the other clips stay light. Each clip on the timeline shows its render status and progress. A clip turns stale when you change its recording settings. Render it again or delete the render to free its disk space. A failed render keeps its reason on the clip until you click **Try again** or **Dismiss**. **Render this clip** saves the project first. A second render waits for the first, and **Cancel** stops either one. Renders are saved with the project.

A clip can also set its own **Camera for real renders**: **Fixed framing** moves the game's camera closer or farther, around the action, higher, or to the side for the whole clip; **Move** goes from a start framing to an end framing across the clip. **Path** flies a free camera through keyframes you place: scrub the preview to a moment, press **Add keyframe**, and set where the camera looks, its distance, orbit, height and field of view (**Frame the fighters** starts from the preview's own view). The keyframes show as diamonds on the clip; click one to change it, drag it (or use the arrow keys) to move it in time, or delete it. Between keyframes the camera follows a smooth curve through every one of them, without stopping or swinging past them, and it holds before the first and after the last. The preview plays the path's pan and zoom, and the real render plays the same path. A path your own AI set over MCP may have keyframes that frame the fighters or follow one of them: the editor keeps them and shows the camera they give; moving such a keyframe's pan or distance by hand makes it an ordinary keyframe. The tracked cameras follow the fighters themselves, fitted to keep both in frame: **Follow**, **Close on me** (weighted to the player doing the combo, tighter), **Sweep** (a slow turn around them) and **Finisher** (after the last hit it moves onto the opponent and pulls back to watch them fly). With a tracked camera, **Freeze on the last hit** holds the moment for 80 frames while the camera swings around it; the clip gets that much longer. A clip with no camera of its own uses the project's **Camera style**, set in **Render for real** (the game's camera unless you pick one). The light preview shows the zoom and pan of a framing or a path only and cannot show a tracked camera, so render the clip to see the real angle. Changing the camera marks a rendered clip stale. A clip with its own camera records in a Dolphin run of its own that plays the replay from the start, so a clip late in a long game takes longer.

Real renders can dress each character in a Vault skin and the stage in a stage skin. **Project skins…** sets them for the whole project; under **Skins for real renders** a clip can keep the project's choice, pick **Vanilla** or pick its own. The light preview draws outlines in port colors and cannot show skins.

Under **Speed and impact**, set a clip's **Speed** from 0.25× to 2×. Dolphin repeats frames in slow motion. The freeze on the last hit always plays at normal speed. **End N frames after the last hit** cuts the clip a set time after its last hit of 3% or more (34 frames, a little over half a second, unless you change it); **Apply to all clips** does the same for every clip, and dragging the Out frame yourself turns it off for that clip. **Impact effects** puts a zoom punch, a white flash and a shake on the clip's biggest hits, at most four, the kill strongest: choose **Off**, **Subtle** or **Strong** for the project in the timeline header, and let a clip keep the project's choice or set its own. In the **Music** lane, **Sync hits to the beat** nudges each clip's speed between its hits, from 0.85× to 1.15×, so the hits land on the song's beats or half beats (the song's tempo is shown beside it; its beats are found once, when it is added). A speed or beat sync change reuses Dolphin footage. The preview approximates impact effects and **Render for real** draws them exactly.

On Windows, with a recording-capable Nucleus Unlocked client and a vanilla Melee ISO, set the clip below **1×** and turn on **Real slow motion (Nucleus Unlocked)** to record in-between frames. It starts off for each clip and requires the game camera and vanilla skins. Changing the speed or beat sync marks the Unlocked footage stale. If Unlocked cannot record the replay, the clip shows a **Dolphin fallback** note and uses Dolphin's frame-repeat slow motion. Unlocked recording needs temporary disk space for the frames.

Click **Save project** to reopen it later. **Quick export (light)** saves the Watch Lite view as an MP4, with the real footage of rendered clips. **Render for real** records missing footage using each clip's settings, reuses up-to-date recordings, and puts the video together. Dolphin recording needs Slippi playback Dolphin and a vanilla Melee disc image.

![Combo Video with replay clips and a music track](../img/08-combo-video.png)

## Stats

Win rates, matchups, stage results and character-specific stats, with baseline comparisons where baseline data exists.

If you have offline games, choose **Online**, **Offline** or **All** at the top. **Offline** counts the games you marked yourself in.

![The Stats page](../img/08-stats.png)

## Ask about your replays and stats

Open **Tracker → AI** and select **Link Patreon** to chat with Randall. Join the Patreon campaign as a free member for a limited amount of chat. Paid memberships include a monthly allowance. If you just joined, select **Check again** in the AI tab.

Ask a question in plain English, such as “How often do I win after losing the first stock?” Add and scan your replay folders in **Settings → Tracker → Replays**, then add any missing Slippi connect codes on **Replays**.

Randall counts your online games and the offline games you marked yourself in. Add “online only” or “offline only” to narrow an answer. Rivals and sets are online only.

The usage meter in chat history shows when your allowance refills. If you reach the session limit, restart Nucleus to continue.

## Lucky Stats

Open **Tracker → Lucky Stats → Me** for **My tournaments**. Use **Link start.gg** or **Settings → Account**
to link your start.gg profile. Your placements, runs, brackets, set details and matched local Slippi replays
are free and work without a Lucky Stats API key.

To add ratings and standings, create a key through **Account Settings** in the **Connect Lucky Stats** card.
Paste it into **API key**, click **Check key**, then search for your tag and select **This is me**.

- **Me** shows your saved profile, Elo title, Player Class, Lucky Rank, mains, advanced stats and event totals.
  Advanced stats show top-percent captions when Lucky Stats provides them. Use **View on Lucky Stats** to open
  your profile for full history and premium analytics, or **Find an event** to check the top standings for your tag.
- **Players** compares head-to-head records, win probabilities and projected Elo changes. Turn on
  **Include online sets** to include those sets in the record. Tracker labels rating estimates and shows
  a dash when odds are unavailable. Premium and Power User keys can look up several player IDs at once.
- **Events** searches Lucky Stats for tournaments and shows standings, upset counts and sibling brackets.
  Select a player in the standings to open their card. Opening an event in **My tournaments** takes you
  to its bracket here. When a start.gg event ID or full event slug matches, standings and the bracket appear
  together. Select a bracket set to see its details and any matched local replays.
- **Region** opens your saved player's regional rankings and highlights your row. Choose a **PR season**
  to see its published or provisional standings. Choose **Show 50** for a longer list or **View Lucky Stats region**
  to open the full rankings on Lucky Stats. Use **View another region** to search by name and
  **Back to my region** to return. If you have no saved player or public region, Region opens the search.
- **Fantasy** lists contests by status and shows each pool and the API key owner's saved draft. Load the global
  leaderboard or enter the ID of a league you belong to. For an open contest, choose **Enter on Lucky Stats**
  or **Edit my draft on Lucky Stats** to open the draft in your browser.

Player search, Compare, and standings show a picture when Lucky Stats supplies one and initials otherwise.

The **LuckyStats.gg** badge in the top right opens the website. The header shows the last reported hourly and
daily request counts. Use **Disconnect** to remove the saved key and profile from this computer. Reconnecting
the same key during a rate-limit cooldown keeps the original retry time.

## Share

**Share** makes a public replay link that plays in a browser, no account or app needed to view. Sharing needs a linked Patreon account; the free tier is enough. Combos need at least 4 moves to be shareable, and an eligible combo can be **Set as profile combo**.

A shared replay, as anyone who opens the link sees it:

![A shared replay in the browser](../img/08-share-page.png)

Open the replay at [ssbmnucleus.net/replay/kgck9a61gy1s](https://ssbmnucleus.net/replay/kgck9a61gy1s).

## Nucleus on your phone

Everything Tracker knows about your games, in your pocket. Pair once and your library syncs to [tracker.ssbmnucleus.net](https://tracker.ssbmnucleus.net), which installs to your Home Screen as **Nucleus** and opens like any other app — no app store, no install.

:::phones
![Every game, newest first](../img/08-mobile-games.png)
![Your combos, biggest first](../img/08-mobile-combos.png)
:::

:::phones
![Stats, computed on the phone](../img/08-mobile-stats.png)
![Your bracket runs](../img/08-mobile-tourney.png)
:::

- **Games.** Your whole library, grouped by month, with stocks, stage and result on every row. Search by opponent name or code.
- **Combos.** The same combos the desktop found, sorted by damage, filterable by character, move count and kills. **Play all** runs them back to back as a playlist, and any combo can be shared as a link.
- **Stats.** Win rates, matchups, stages, sessions and playtime, worked out on the phone from your synced games.
- **Tourney.** Your start.gg bracket runs, with seed-versus-finish for every event and your replays matched to the sets.
- **Replays play on the phone.** The same 2D view as **Lite** on desktop — projectiles, moving platforms, Stadium transformations, real shield sizes — with input display and action overlays. No Dolphin and no video files, so a game is a couple of hundred kilobytes.

The game list, combos and stats live on the phone once synced, so they open instantly and keep working on tournament wifi.

**The phone app and whole-library sync come with any paid Patreon tier, from $5/month.** Open desktop **Settings → Account** and press **Link Patreon**. **Settings → Tracker → Cloud** then shows what your account includes and the next step. Pick a tier at [patreon.com/cw/ssbmSc00p/membership](https://www.patreon.com/cw/ssbmSc00p/membership). A free Patreon membership already unlocks replay sharing; a Follow is not a membership, so choose **Join**. Paying also pays for the app's development.

Once you're on a paid tier, Nucleus turns on **Process new replays** and **Sync to your cloud library** for you (unless you set them yourself) and starts uploading.

### Pairing your phone

**Settings → Tracker → Cloud** on desktop is what uploads your library (the **Cloud library** card shows the progress).

1. **On desktop:** check **Settings → Tracker → Replays** for your replay folders and let Tracker finish indexing your games.
2. **On your phone:** open [tracker.ssbmnucleus.net](https://tracker.ssbmnucleus.net).
3. **On your phone:** add it to your Home Screen, then close your browser. Open it from the Home Screen shortcut from now on, not from a browser tab.
4. **On desktop:** open **Settings → Tracker → Cloud** and press **Pair your phone** in the card at the top. A QR code appears.
5. **On your phone:** open Nucleus from the Home Screen and scan the QR code on your desktop screen.

That's it. Your replays start uploading — with a big library this takes a while, and you can watch the progress in **Settings → Tracker → Cloud**. Keep desktop Nucleus open while it runs; **Sync now** starts a sync by hand.

The QR code expires after two minutes; **Pair your phone** again for a new one. Until a phone has connected, the card at the top of **Cloud** lists these steps beside **Pair your phone**.

If your membership ends, the phone stays paired and keeps what it already has; renew on Patreon and syncing picks up again.

![Pair your phone in Settings → Tracker → Cloud](../img/08-vault-pairing.png)

The phone app before pairing, with the scan button and the subscribe link:

![The phone app](../img/08-mobile-shell.png)
