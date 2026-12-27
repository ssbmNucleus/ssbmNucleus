# Combos

Open **Combos** in Tracker to browse sequences from your indexed replays.
Use the character, opponent, stage, length and damage filters to narrow the
list. **My combos** and **On me** use your saved connect codes.

Follow-ups can stay in the same row through hitstun, tumble, knockdowns, techs,
shield stun, and grabs or throws. After a brief return to control, a follow-up
that still belongs to the exchange is labeled a string. A longer return to
control or a counterattack ends the sequence.

**Best** sorts the combos you would put in a combo video first, with a short
line under each saying why. A kill counts most, and only when the opponent died
from the hit: a recovery they failed afterwards is not one. Then come many
different moves, speed, true combos, early kills and zero-to-deaths. A long
string without a kill still ranks well. The same throw or ground move over and
over, two-hit combos and games against a CPU rank low; repeating an aerial is
fine. After an update, Nucleus ranks your older combos in the background when
you open the tab. It takes about a minute for a very large library and doesn't
read your replays again.

Each row lists the combo's moves in order. When they don't fit, the list
scrolls sideways inside the row: use the mouse wheel over it, drag it, or swipe
on a trackpad. A fade marks the side with more moves. Point at the list to see
the whole sequence.

The controls stay in place while library details arrive. Controls that need
those details become available once they load. Use **Retry details** if that
request fails. If games still need analysis, use **Analyze now**; the same
status area shows its progress. When nothing remains to analyze, it says
**Analysis complete** and hides the analysis button until new games are pending. The library total and combos-found count include
only sequences with at least four moves, across the library; they do not apply
your current character or damage filters.

After an update to combo detection, **Analyze now** reanalyzes previously
indexed replays. The list stays available while Tracker replaces the results
game by game.

## Make a video

Open **Tracker → Combo Video** and click **Add combo**. Search your combos or choose a frame range from a replay, and point at a result to watch it in a light preview. Add it to the timeline or keep it in the bin. Drag clips into order, and select a clip to trim, duplicate, or remove it. Choose **Fade through black** if you want a fade between two clips.

Both players’ combos from **Offline** games appear in Combo search. To use a moment
without a detected combo, choose **Replay ranges**, filter by character, stage or month,
then click **Set range** and enter the first and last frames.

Pick a song in **Music**. The offset skips the start of the song, and **Fade out** sets how many seconds the song fades before the video ends. Preview the edit and click **Save project** to reopen it later.

**Render this clip** records one clip, so the preview can show the real game for it. The clip's badge shows its progress and turns **Stale** when its recording settings change. Vault skins and stage skins are set for the project under **Project skins…**, and each clip can override them. A clip can also reframe the game's camera for its real render (**Fixed framing** or a **Move** from one framing to another), fly a free camera along a **Path** of keyframes you place on the clip (scrub, **Add keyframe**, set the camera; drag a keyframe's diamond to move it in time; the camera follows a smooth curve through every keyframe; a path your own AI set over MCP may frame or follow the fighters, and the editor keeps that), or use a tracked camera that follows the fighters (**Follow**, **Close on me**, **Sweep**, **Finisher**), optionally with **Freeze on the last hit** (80 frames longer); the light preview shows only the zoom and pan of a framing or a path. Clips without a camera of their own use the project's **Camera style** from **Render for real**. The light preview cannot show skins.

Under **Speed and impact**, a clip's **Speed** goes from 0.25× (slow motion) to 2×. Dolphin repeats frames in slow motion. A freeze on the last hit plays at normal speed. **End N frames after the last hit** cuts the clip a set time after its last hit of 3% or more (34 frames by default, 10 to 120); **Apply to all clips** does it for every clip, and setting the Out frame by hand turns it off. **Impact effects** adds a zoom punch, a flash and a shake on a clip's biggest hits (the kill hits hardest): pick **Subtle** or **Strong** for the whole project in the timeline header, or for one clip. In the **Music** lane, **Sync hits to the beat** nudges each clip's speed a little (0.85× to 1.15×) between its hits so they land on the song's beats; Nucleus finds the beats once, when the song is added. Speed, beat sync and impact effects reuse Dolphin footage. The preview draws the effects roughly; **Render for real** draws them exactly.

For in-between frames in a clip below **1×**, turn on **Real slow motion (Nucleus Unlocked)** under **Speed and impact**. It requires Windows, a recording-capable Unlocked client, the game camera, and a vanilla look and Melee ISO. Changing its speed or beat sync marks its footage stale. If Unlocked cannot record the replay, the clip shows a **Dolphin fallback** note and plays Dolphin's frame-repeat slow motion.

**Quick export (light)** saves the Watch Lite preview as an MP4, using the real footage of rendered clips. **Render for real** records missing footage using each clip's settings and reuses up-to-date footage.

## Sharing

Public combo links require at least **four moves**. Multiple hits from a
single attack count as one move. A kill does not exempt a shorter sequence.
Your local library can keep those shorter sequences for browsing and playback,
but their Share button explains why a public combo link is unavailable.

An eligible combo does not have to be uploaded already. Sharing prepares its
replay when needed, so the first share can take longer than later shares.

## Related Pages

- [Stats And Tournaments](Stats-And-Tournaments.md)
- [First-Run Setup](First-Run-Setup.md)
