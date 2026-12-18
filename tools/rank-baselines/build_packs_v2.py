"""Aggregate analyzer_v2 rows into baseline packs for the in-app coach.

Inputs
  $MELEE_MINE_ROWS/<CHAR>_<tier>-<tier>_aN.jsonl     ranked-shard rows (default ~/melee-mine/rows)
  data/v2_rows_summit.jsonl                            summit corpus rows
  data/{diamond,master}_falco_marth_events.json        tier OOS tables (v1 mining)

Output packs (default --out app/backend/tracker/baselines):
  manifest.json                     tiers/chars available + provenance
  <tier>/<Char>.json                population pack per tier x character

Incremental: re-run any time; aggregates whatever row files exist so far.
"""
import argparse
import glob
import json
import os
import sys

# three levels up: this script lives at <repo>/tools/rank-baselines/, and REPO must
# be the repo (data/ is the untracked corpus at the repo root).
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "app", "backend"))
from tracker.stats import pack_math  # noqa: E402
from tracker.stats.pack_math import oos_table  # noqa: E402

DATA = os.path.join(REPO, "data")
ROWS_DIR = os.environ.get("MELEE_MINE_ROWS") or os.path.join(os.path.expanduser("~"), "melee-mine", "rows")

MIN_GAMES_CHAR = 150      # only publish a tier x char pack above this
MIN_GAMES_CHAR_SUMMIT = 30  # the summit corpus is small but precious
MIN_GAMES_MATCHUP = 75
MIN_GAMES_STAGE = 40


def build_pack(rows, tier, char):
    return pack_math.build_pack(rows, tier, char, min_matchup=MIN_GAMES_MATCHUP,
                                min_stage=MIN_GAMES_STAGE)


# Rows mined before the 2026-07-14 ATTACK_NAMES fix carry move names from a
# table that was shifted one id down across ids 1-20 (see tracker/stats/analyzer.py).
# The stored (wrong) name still identifies the original id uniquely, so
# translate to the canonical name at load time. Throws/getups were always
# correct and pass through. When the rows archive is ever RE-MINED with the
# fixed analyzer, delete this remap — applying it to already-correct names
# would shift them again.
OLD_MOVE_NAME_FIX = {
    "jab": "misc", "jab2": "jab", "jab3": "jab2", "rapid jabs": "jab3",
    "dash attack": "rapid jabs", "ftilt": "dash attack", "utilt": "ftilt",
    "dtilt": "utilt", "fsmash": "dtilt", "usmash": "fsmash",
    "dsmash": "usmash", "nair": "dsmash", "fair": "nair", "bair": "fair",
    "uair": "bair", "dair": "uair", "neutral-B": "dair", "side-B": "neutral-B",
    "up-B": "side-B", "down-B": "up-B", "attack21": "down-B",
}


def _fix_move_names(row):
    for field in ("deaths", "kills"):
        for d in row.get(field) or []:
            by = d.get("by")
            if by in OLD_MOVE_NAME_FIX:
                d["by"] = OLD_MOVE_NAME_FIX[by]
    return row


def load_rows(path, seen=None):
    """Load a rows JSONL. `seen` (a shared set of (file, port) keys) dedupes
    across ALL loaded files: shard filenames are dataset-unique hashes, so
    duplicate rows — e.g. from the Modal warm-container accumulation bug, or
    the same shard mined by two lanes — collapse to one copy."""
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue          # tolerate a mid-write tail line
            if seen is not None:
                key = (row.get("file"), row.get("port"))
                if key in seen:
                    continue
                seen.add(key)
            rows.append(_fix_move_names(row))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(
        REPO, "app", "backend", "tracker", "baselines"))
    ap.add_argument("--date", default=None, help="generated-on stamp for manifest")
    args = ap.parse_args()

    # ---- gather rows per tier (all mined character folders).
    # SAME-TIER shards only: a cross-tier row (e.g. a master farming
    # platinums) has inflated outcome stats and would poison the tier
    # baseline. Cross-tier rows are a separate future study.
    tier_rows = {}
    shard_files = []
    seen = set()          # global (file, port) dedup across every shard file
    dropped_rank = 0
    for p in sorted(glob.glob(os.path.join(ROWS_DIR, "*_a*.jsonl"))):
        base = os.path.basename(p)
        pair = base.split("_")[1].split("-")         # ["diamond","diamond"]
        if len(pair) != 2 or pair[0] != pair[1]:
            continue
        shard_files.append(p)
        tier = pair[0]
        kept = []
        for r in load_rows(p, seen):
            # rows stamp the player's rank from the netplay name; a mismatch
            # with the file's tier means cross-shard contamination — drop it
            if r.get("rank") and r["rank"] != tier:
                dropped_rank += 1
                continue
            kept.append(r)
        tier_rows.setdefault(tier, []).extend(kept)
    if dropped_rank:
        print(f"dropped {dropped_rank} rows with rank/tier mismatch "
              f"(cross-shard contamination guard)", flush=True)
    summit_path = os.path.join(DATA, "v2_rows_summit.jsonl")
    if os.path.exists(summit_path):
        tier_rows["summit"] = load_rows(summit_path)

    os.makedirs(args.out, exist_ok=True)
    manifest = {"version": 2, "generated": args.date,
                "source": "erickfm/melee-ranked-replays (MIT) + summit11 corpus",
                "tiers": {}, "shards_aggregated": [os.path.basename(p) for p in shard_files]}

    for tier, rows in tier_rows.items():
        by_char = {}
        for r in rows:
            by_char.setdefault(r["char"], []).append(r)
        tdir = os.path.join(args.out, tier)
        os.makedirs(tdir, exist_ok=True)
        published = {}
        min_games = MIN_GAMES_CHAR_SUMMIT if tier == "summit" else MIN_GAMES_CHAR
        for char, crows in sorted(by_char.items(), key=lambda kv: -len(kv[1])):
            if len(crows) < min_games:
                continue
            pack = build_pack(crows, tier, char)
            fn = char.replace("&", "and")
            json.dump(pack, open(os.path.join(tdir, fn + ".json"), "w"), indent=1)
            published[char] = len(crows)
        manifest["tiers"][tier] = {"chars": published,
                                   "total_rows": len(rows)}
        print(f"{tier}: {len(rows)} rows -> {len(published)} char packs "
              f"({', '.join(f'{c}:{n}' for c, n in list(published.items())[:6])}...)",
              flush=True)

    # ---- tier situation tables per matchup, from the rows' embedded events.
    # OOS uses Falco rows only (the option classifier is Falco-tuned: "shine
    # OOS"); ledge/tech/knockdown options are universal mechanics, so those
    # tables also publish per character later if wanted — for now they too
    # aggregate Falco rows so every table answers "what do <tier> Falcos do".
    # Legacy v1 OOS event files seed diamond/master vs Marth as a fallback.
    MIN_SIT_EVENTS = 300
    SITUATION_FIELDS = {"out_of_shieldstun": "oos", "ledge": "ledge",
                        "tech": "tech_opt", "knockdown": "knockdown"}
    situations = {s: {} for s in SITUATION_FIELDS}
    for tier, fn in (("diamond", "diamond_falco_marth_events.json"),
                     ("master", "master_falco_marth_events.json")):
        p = os.path.join(DATA, fn)
        if os.path.exists(p):
            events = [tuple(e) for e in json.load(open(p))]
            situations["out_of_shieldstun"].setdefault(tier, {})["Marth"] = {
                "situation": "out_of_shieldstun", "matchup": "Marth",
                "tier": tier, "swing_rule": 1, **oos_table(events)}
    for tier, rows in tier_rows.items():
        for sit, field in SITUATION_FIELDS.items():
            per_mu, n_games_mu, rule_mu = {}, {}, {}
            for r in rows:
                if r["char"] != "Falco" or not r.get(field):
                    continue
                per_mu.setdefault(r["vs"], []).extend(tuple(e) for e in r[field])
                n_games_mu[r["vs"]] = n_games_mu.get(r["vs"], 0) + 1
                # the oldest swing rule among the rows (analyzer.SWING_RULE;
                # rows mined before the stamp are rule 1): the coach leaves
                # avg_swing out of a table that is behind the player's rows
                rule_mu[r["vs"]] = min(rule_mu.get(r["vs"], 99), r.get("swing_rule", 1))
            for mu, evs in per_mu.items():
                if len(evs) >= MIN_SIT_EVENTS:
                    situations[sit].setdefault(tier, {})[mu] = {
                        "situation": sit, "matchup": mu, "tier": tier,
                        "n_games": n_games_mu[mu], "swing_rule": rule_mu[mu],
                        **oos_table(evs)}
    situations = {s: t for s, t in situations.items() if t}
    if situations:
        json.dump(situations, open(os.path.join(args.out, "situations.json"), "w"),
                  indent=1)
        for sit, tiers in situations.items():
            for tier, mus in tiers.items():
                print(f"situations/{sit}/{tier}: vs {len(mus)} matchups", flush=True)

    json.dump(manifest, open(os.path.join(args.out, "manifest.json"), "w"), indent=1)
    print("PACKS BUILT ->", args.out, flush=True)


if __name__ == "__main__":
    main()
