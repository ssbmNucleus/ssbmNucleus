# Replays

Open **Replays** in Tracker to browse every game Nucleus has indexed from your
replay folders. Games are grouped by month, newest first. Use the
character, opponent, stage, replay date (UTC), result, and singles/doubles filters to narrow the
list. When an online replay's metadata has no names, Tracker reads player names and
connect codes from the start of the game.

With a saved connect code, the list includes your games and **Offline** replays from consoles
or local play. Choose **Any result → Offline** to see only games where no player has a code.
Ports identify players, such as **P2 Falco vs P4 Marth**. Either character filter matches any
offline port. Games without a timestamp appear under **Unknown date**.

Games with a CPU in them and games you played alone, such as Training, are left out of the list and its
counts, and out of the Combo Video pickers. Turn on **Show CPU and practice games** in the filters to
include them; Tracker remembers your choice. Target Test and Home-Run Contest recordings are never listed.

A console does not record who you are, so an offline game has no win or loss until you say which
player you were: click your character in the row. If you used that character in other offline games,
Nucleus offers to mark those too, where only one player used it. Click your character again to clear it.
The phone app shows the same result after the next sync. Games you marked count in
[Stats](Stats-And-Tournaments.md) under **Offline** and **All**. They never affect opponent history.

To mark many at once, ask Randall or [your own AI](Assistant.md): "mark all the blue Falco games today as me".
You can name the character, costume color, port, stage and dates. A game that two players fit, such as two
blue Falcos, is left alone and reported; say the port to settle it. It can also unmark, or just tell you what it
would mark.

A game that was cut off, for example by switching the Wii off, is listed up to where the recording
stopped, once the file has been unchanged for ten minutes.

## Replay folders

Open **Settings → Tracker → Replays** to see the automatic Slippi Launcher folder and any folders you
previously chose. Nucleus Unlocked saves its replays to that Slippi folder too; its own folder is listed only
when there is no Slippi folder, or once it holds replays. If you pick a replay folder in Nucleus Unlocked's own
settings (**Game → Replays**), Tracker lists it as **Nucleus Unlocked (chosen folder)** and scans it, month
folders included. A project game's own settings can choose one too, and so can Nucleus Unlocked when you start
it yourself, outside Nucleus. A chosen folder inside another listed folder, or inside another chosen folder, is
not listed again: it is scanned as part of that folder. While a chosen folder is missing, for example on a
drive that is unplugged, it is left out of the list without a warning and comes back with the drive. To stop
scanning it, change the folder in the game's settings.
Select **Add folder…** to include another directory and its subfolders.
Separate copies of a replay count as separate games.

Tracker reads `.slp` replays and compressed `.slpz` ones (made by the slpz tool or Nucleus Unlocked), and
stats, combos, **Lite**, **Watch** and Combo Video work the same for both. A `.slp` and a `.slpz` with the same
name in the same folder count as one game, and a replay you compress or unpack in place keeps its history.
To play a `.slpz`, Nucleus unpacks a temporary copy in its own data folder, never in your replay folder.

If a listed folder with indexed games disappears or a scan finds no replays in it, Tracker shows **Missing**
and keeps its indexed games. A chosen folder is not shown as Missing: it leaves the list instead, and its games
stay. One that sits inside another listed folder is part of that folder, so if you move it away, its games
leave Tracker on the next scan, as any moved subfolder's do, and come back when it returns. When you remove a folder you added, choose **Keep games** or **Forget games**.
**Forget games** removes the folder's games, combos, and related history from Tracker. Your replay files
stay on disk. If another listed folder includes those files, Tracker can add them again on a future scan.
A scan that has trouble reading a folder or replay file shows a warning here and in Settings.

## Playback

Each row has:

- **Lite**: an instant in-app preview, with no Dolphin needed (1v1 games only).
  Each player's percent, stock icons and series emblem sit in their port's
  place along the bottom, drawn with the game's own digits (read from your
  Melee disc) and coloured by damage as in the game. Beside the stage, **Combos & kills** lists the game's combos and
  lost stocks in play order; click one to jump to that moment. To export only
  part of the game, set **Start** and **End** beside the scrubber (keys **I**
  and **O**) or drag along the conversion strip, then click **Export section
  GIF**.
- **▶ Watch**: plays the game in Slippi's playback Dolphin, embedded in the
  app. You can dress the players and stage with skins from your vault, record
  the game to a video, switch to widescreen, hide the player names, or turn
  off the music. While you only watch, a seek bar under the game shows the
  time played and the game's length. Click or drag it to jump, or use the
  arrow keys to move 5 seconds. Dolphin loads the replay again and
  fast-forwards to that point, which can take a few seconds. Recordings,
  combos and playlists have no seek bar.
- **▶ MU** opens a start page for watching the replay in Nucleus Unlocked with your clean Melee disc.
  If you see **Speed**, choose **1x**, **0.5x**, **0.25x**, **0.2x** or **0.1x**, then click **Start**.
  Tracker remembers your choice. Older clients show only **Start**.

**No music** mutes the stage and menu music and keeps everything else: sound
effects, character voices, and the announcer. Like **Widescreen (16:9)**, it
applies whether you only watch or also record, and it changes nothing about
how the game plays back. Both options are in the single-game Watch popup and
in the playlist popup (Replays and Combos tabs).

## Watching or recording several games at once

The controls are at the top right of the filters, like the Combos tab's
playlist.

- **Latest games:** set the number next to **▶ Play** (25 by default) and
  click it. This queues your most recent games that match the current filters.
- **Pick exact games:** tick the checkbox at the left of each game you want.
  Your selection stays when you change pages, open other months, or change
  filters. The button becomes **▶ Play N selected**. Shift-click a checkbox to
  tick (or untick) every game between it and the last one you clicked.
  **Select shown** adds every game on the open pages, and **Clear** empties the
  selection.

The games play back to back, **start to finish**: ticked games in the order
you ticked them, the latest-games button oldest first. As with a
combo playlist, you can pick one skin per character and one variant per stage.
Nucleus builds a single ISO that dresses every game in the queue.

Tick **Record to video** to save **each game as its own video file**. The
popup shows the folder the videos go to; click **Change…** before you start
to pick another one. Files are named `playlist_<date-time>_<number>_<replay
name>.mp4`, so they sort in the order they played. The recording takes as long
as the games themselves. The progress line shows which game is recording
("Recording game 3 of 12"), and **Stop recording** ends the batch after saving
the game in progress. Every game already saved is kept. **Compress for
Discord** compresses each game's video separately, so each one fits under
Discord's 10 MB limit. Long games are saved at a lower resolution to fit. If
every selected game is a 1v1, **Watch Lite** steps through them in the app
instead.

A combo playlist (from the Combos tab) still records as one video.

If Dolphin produces no audio or video encoding fails, recording reports an
error. It does not save a silent fallback video. Videos already completed in a
playlist remain available.

A single playlist holds up to 2,000 games. If you select more, only the first
2,000 are played.

## Ask about your replays and stats

Open **Tracker → AI**, link Patreon, and ask a question in plain English, such as
“How has my win rate vs Marth changed month to month?”
Free Patreon members get limited chat usage. Paid members get a monthly allowance.
Scan your replay folders and add your Slippi connect code on **Replays** so Randall
can find your games.

## Related Pages

- [Combos](Combos.md)
- [Stats And Tournaments](Stats-And-Tournaments.md)
- [First-Run Setup](First-Run-Setup.md)
