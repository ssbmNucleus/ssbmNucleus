# Reporting a Bug

Something broke? Open **Settings → General → Bug Report** and click **Report a Bug**.

## What it does

1. You describe what happened (and how to make it happen again — the more
   repro detail, the better).
2. The app attaches its own logs automatically. You don't have to find any
   files.
3. The report goes **privately to the developer** — it is never posted in the
   public Discord server.

Optionally leave a Discord handle or email so you can be reached with a fix
or a follow-up question. Reports without contact info are welcome too.

## Send a crash report from Unlocked

After a crash, the game's card in **Unlocked → Games** shows the error or says the log has no error line.
Common Windows exit codes are shown in words, such as **access violation**. **Send crash report** on
the card lets you review the available game logs and crash text before sending the report.

## Report a problem or idea from Unlocked

Open **Unlocked → Games** and click **Report a problem or idea** at the top of
the page to report on the last game you played. You can pick a different game
in the form.

- **Problem** includes the selected game's available log, console output,
  crash report text and details about how the session ended. Close a running
  game first to include its session.
- **Idea** sends the note and report details by default. Select **Include my
  last game's log** to add logs.

**What is sent** lists the files and sizes, along with the version, platform
and time. **Send Report** uploads the saved preview. If the preview expires
after 15 minutes, review the fresh preview before sending. When you request
game logs for a game with no recorded session, the preview shows which app
logs will go instead. Tokens and personal file paths are removed from the
note. The names and connect codes you type there and your optional contact
details are sent as entered. Game files are scrubbed for Slippi names and
connect codes. The Unlocked crash dump stays on your computer.

## When Randall gets something wrong

If a Randall conversation goes wrong, report it from the chat itself. Click the
small flag in the chat's top-right corner (on the phone, tap the flag in the
Randall header). You can say what went wrong and leave a contact if you want.
**What gets sent** shows exactly what is included: the conversation, what
Randall did in it, which model answered, and any errors. It never includes
your AI key. The conversation goes privately to the developer and is not public.

If you gave Randall files in that chat (for example a model ZIP to import),
the report shows a checkbox: **Include the files I attached**. It is on by
default, because the developer usually needs your exact file to see the same
problem. Randall's preview pictures of your model go with them. Files that are
too big are listed by name and size instead. Game files from your ISO and your
vault are never sent. Untick it to send only the conversation.

## If Nucleus will not open

The startup window says what went wrong and what to do about it. Follow that
step, then press **Retry**.

If it keeps failing, press **Copy log** and send it to us on Discord.
**Show log file** opens the folder with the saved copy. The log contains the
app version, operating system, CPU, and the error. Nothing is sent
automatically. If Nucleus opens later, **Report a Bug** attaches that log.

## Update first

If a newer version of Nucleus is available, the form asks you to update
before reporting — many reports turn out to be bugs that are already fixed.
The Settings tab shows a gold dot whenever an update is waiting.

## What's in the logs

If the 3D viewer fails to start, its error includes details from the renderer.
Include that message in your report and mention which costume you opened.

- The app's own log files (what you clicked, what the builder did, any
  errors).
- A `diagnostics.txt` with your app version, OS, and where the app keeps its
  files.
- Optionally, Slippi Dolphin's logs and crash dumps — tick the checkbox if
  your problem happened **in game** (a crash while playing a Nucleus-built
  ISO). Never replays or ISOs.

Before anything is sent, your Windows/mac/Linux **username is scrubbed from
file paths**, including usernames with spaces, and anything that looks like a
login token is blanked.

## If sending fails

- **"Update first"** — install the update from Settings → General → Updates, reproduce
  the bug, then report.
- **No connection** — the report needs internet; try again later.
