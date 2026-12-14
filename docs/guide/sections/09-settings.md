# 9. Settings

Select **Settings** in the header from Nucleus, Tracker, or Unlocked. It opens on the tab for the mode you came from. The same shared sections and mode tabs are available from there.

## General

- **Sound** controls app sound effects and volume.
- **Updates** checks for and installs app updates. A gold dot beside **Settings** means an update is waiting.
- **Community** opens the Discord. **Bug Report** opens the report form. See [Troubleshooting](10-troubleshooting.md).
- **Credits** lists contributors and their links.

## Files & setup and Account

- **Vanilla ISO** is the original NTSC 1.02 disc image used for project builds, xdelta patches and Unlocked. **Find ISO** checks for another path saved before the upgrade, then looks in Slippi's game folder. **Browse** or **Change** opens the file picker.
- **Slippi Dolphin** is the netplay folder for Dolphin playback and texture packs. **Find Slippi Dolphin** checks for another saved path and looks for the Slippi Launcher installation. **Browse** or **Change** opens the folder picker.
- **First-Time Setup** has **Run Setup Again**.
- **Account** holds your sign-in for Upload (your ssbmnucleus.net account or Discord; either one is enough) and Patreon membership for cloud features and Randall. **Tournament profile** below it connects your start.gg profile for Tracker.

After an upgrade, paths that are missing still appear with **Find** and **Browse**.

## Storage & backups

- **Data location** shows where the app keeps its Vault, projects, output, extracted assets, local history and temporary files. Choose a drive or parent folder and schedule the move for the next launch. Replay folders and ISOs stay where they are.
- If startup offers **Use this folder**, check the path, last-used date, and Vault skin and project counts before confirming. Nucleus remembers the folder and resumes a scheduled move. If the folder is busy, close other Nucleus windows and tools and try again.
- **Vault Backup & Restore** saves the Vault and Tracker history in a ZIP. Restore with **Merge** or **Replace**. Replace restores saved Combo Video projects and songs with fresh clip render history. Your Melee ISO and Slippi Dolphin settings stay on this computer.

## Nucleus

- **Tools & Vault** has storage controls for the Vault and texture packs.
- **Export skins** opens the same chooser as [Export skins on the Characters grid](04-vault.md#exporting-skins).
- **AI** lets you connect your own AI over MCP, download the model import tools or open the creation toolkit setup guide. For OpenCode, save the copied setup as `opencode.json` or merge its `mcp` section into your existing OpenCode configuration. Run `opencode mcp list` in that folder to check the connection.

## Tracker

- **Replays** shows the automatic and added replay folders. Add or remove a folder, choose whether to keep its indexed games when you remove it, or scan for games. See [Replay folders and scan warnings](08-tracker.md#replays).
- **Cloud** shows what your Patreon membership includes and holds phone pairing, sync, and upload history. **Process new replays** works with or without Patreon. Use **Account** to link or manage Patreon. Return to Nucleus after changing your pledge to refresh both cards.

## Unlocked

- Select **Game settings** in **Settings → Unlocked** or on the **Games** page to open the game's own settings window. The button says **Settings window open** while it is open. If the window fails to start, the reason appears below the shortcut until you try again.
- Adjust **Volume** and toggle **Music** from the Unlocked top bar.
- The line under **Game settings** shows the client version and says when a staged update will be used. In **Unlocked → Games**, install or update from the **Nucleus Unlocked** card. Open its **⋯** menu to check for updates manually or see client details. After a canceled or failed update, a successful check brings back **Update** if the version is still available. The message stays visible until you retry.
