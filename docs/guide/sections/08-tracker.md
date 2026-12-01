# 8. Tracker

Click **Tracker** in the switch under the name in the top left. It indexes your Slippi replays for playback, combos and stats. All of that is free and local.

![Tracker mode](../img/08-tracker-home.png)

On **Replays**, scan for games and add any other connect codes you play under.

All of it goes to your phone too — see [Nucleus on your phone](#nucleus-on-your-phone) at the end of this chapter.

## Replays

Open **Settings → Tracker → Replays** to see where Tracker looks for `.slp` files. The Slippi Launcher folder is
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

Search your games by character, opponent, stage and result, then click one. For online games
with no player names in the replay metadata, Tracker reads names and connect codes from the start of the game.

![The Replays list](../img/08-replays.png)

**Lite** plays it in the app as a 2D view, no Dolphin: play, seek, jump between conversions, save a GIF.

![Lite playback](../img/08-watch-lite.png)

**Watch** plays the real replay in Dolphin with Vault skins of your choice on each player and a stage variant, and can record it. On Windows, Dolphin shows inside the app.

## Combos

Combos found in your replays. Filter by character, opponent, move count and damage, or **Kills only**. Multiple hits from one move count as one move.

![The Combos page](../img/08-combos.png)

## Stats

Win rates, matchups, stage results and character-specific stats, with baseline comparisons where baseline data exists.

![The Stats page](../img/08-stats.png)

## Tournaments

Link your start.gg profile (**Link start.gg** on the page, or **Settings → Account**). Nucleus pulls your brackets and matches your replays to your sets.

![The Tournaments page](../img/08-tournaments.png)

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
