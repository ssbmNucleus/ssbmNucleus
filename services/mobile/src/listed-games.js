// listed-games: which synced games the phone lists.
import { isOffline, isPractice } from '../../../app/frontend/src/tracker/replays/replayLabel.js'
import { practiceShown } from '../../../app/frontend/src/tracker/replays/practiceGames.js'

// Desktop parity (indexer.VANILLA_STAGE_IDS / VANILLA_CHAR_IDS): games on
// modded stages or featuring modded characters ("Char 26") are synced but
// never surfaced — no names, no icons, and the renderer can't dress them.
const VANILLA_STAGES = new Set([2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14,
  15, 16, 17, 18, 19, 20, 22, 23, 24, 25, 27, 28, 29, 30, 31, 32])
export const vanillaChar = (c) => c != null && c >= 0 && c <= 25

/**
 * The games the phone lists, by the desktop's rule (indexer._build_filter,
 * scope "browser"): yours, and offline ones where nobody has a connect code,
 * such as a Wii's. A game other people played online is not listed. With no
 * codes claimed yet there is no "yours", so everything is.
 */
export function listedGames(games, claimed) {
  return games.filter((g) => VANILLA_STAGES.has(g.stage)
    // solo training-mode replays (one port) aren't watchable games — the
    // corpus has hundreds and they rendered as weird one-player rows
    && (g.players || []).length >= 2
    && (!claimed || g.user_port != null || isOffline(g.players))
    && g.players.every((p) => vanillaChar(p.character)))
}

/** `games` without the CPU and practice ones, unless the player's switch shows
 * them. Applied where games are drawn or counted: the library keeps them all. */
export function shownGames(games) {
  return practiceShown() ? games : games.filter((g) => !isPractice(g.players || []))
}
