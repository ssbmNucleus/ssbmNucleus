# 10. Troubleshooting

## Report a bug

**Settings → General → Bug Report → Report a Bug** is for the SSBM Nucleus app. For a problem in a game, use **Report a problem or idea** in Unlocked instead. Say what happened and how to reproduce it. App logs attach automatically. Tick the Dolphin logs option for in-game problems.

![The bug report form](../img/11-bug-report.png)

For Unlocked problems and ideas, use the form on the Games page. See [Unlocked in The basics](02-basics.md).

## "Windows Smart App Control blocked …"

On Windows 11 with Smart App Control turned on, Windows blocks a program file it does not trust. When this happens to a file that comes with Nucleus, Nucleus names the file and stops that step. Older versions showed only Windows error 0x800711C7, often when creating a project. Nucleus signs its installer but not every file inside it, and Smart App Control has no exception for a single app, so that step only runs with Smart App Control turned off (Windows Security > App & browser control). Windows explains what turning it off means before you do. Report it with **Report a Bug** so we know which file it was.

## Nucleus takes long to start, or will not start

Nucleus unpacks its program files each time it starts, and an antivirus may scan every one of them. If that takes a while, a small window shows what Nucleus is doing. After a minute you can choose **Keep waiting** or **Retry**.

If Nucleus cannot start, the window says why and what to do. When it says Nucleus was blocked, closed or is missing a file, open your antivirus, allow or restore `mex_backend.exe`, then press **Retry**. If it still fails, press **Copy log** and send it to us on Discord.
