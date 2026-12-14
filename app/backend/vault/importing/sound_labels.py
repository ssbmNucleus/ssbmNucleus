"""Link sound samples to the moves that request them on the user's disc."""
from collections import defaultdict
from functools import lru_cache
import logging
import re
import struct

from core.constants import CHAR_PREFIXES
from core.narrator import parse_sem, SEM_PLAY_SOUND
from shared.vanilla_extract.vanilla_refs import list_files_in_iso
from vault.echo import moves
from vault.echo.commands import GO_TO, RETURN
from vault.echo.subactions import FighterDat
from vault.importing import skin_sounds
from vault.importing.sound_banks import resolve_character

logger = logging.getLogger(__name__)

# Shared terms in the m-ex sample names. Some sounds (notably damage
# reactions) are triggered by game code rather than animation commands.
_TERMS = {
    'atk': 'Attack', 'attack': 'Attack', 'jump': 'Jump', 'appeal': 'Taunt',
    'yarare': 'Hurt', 'huttobi': 'Launched', 'gake': 'Ledge', 'otto': 'Teeter',
    'hosikie': 'Star KO', 'rakka': 'Fall', 'hura': 'Dizzy', 'ukemi': 'Tech',
    'nemuru': 'Sleep', 'nemuri': 'Sleep', 'motiage': 'Lift', 'hissatu': 'Special',
    'change': 'Transform', 'win': 'Victory', 'kati': 'Victory',
}


def _motion(action):
    key, _ = moves.classify(action.motion, action.index)
    label = moves.LABELS.get(key.removeprefix('air'))
    if label:
        return label
    for prefix, label in [('JumpAerial', 'Double jump'), ('Jump', 'Jump'), ('Escape', 'Dodge'),
                          ('DamageFly', 'Launched'), ('Damage', 'Hurt'), ('FuraSleep', 'Sleep'),
                          ('FuraFura', 'Dizzy'), ('Appeal', 'Taunt')]:
        if action.motion.startswith(prefix):
            return label
    return re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', action.motion)


def _calls(fighter, action):
    pending = [fighter.script(action.index)]
    seen = set()
    while pending:
        script = pending.pop()
        if not script or script.offset in seen:
            continue
        seen.add(script.offset)
        for cmd in script.commands:
            if cmd.after_end or cmd.code == RETURN:
                break
            for key, value in cmd.fields.items():
                if key.startswith(('sfx_id', 'sound_id')) and value:
                    yield value
            if cmd.pointer is not None and cmd.pointer not in seen:
                pending.append(fighter.decode_script(cmd.pointer))
            if cmd.code == GO_TO:
                break


def _samples(data):
    for bank, scripts in enumerate(parse_sem(data)):
        for index, script in enumerate(scripts):
            for op, sample in script:
                if op == SEM_PLAY_SOUND:
                    yield bank * 10000 + index, sample


@lru_cache(maxsize=64)
def _disc_labels(iso, modified, canonical, language, base, count):
    files = {f['name'].lower(): f for f in list_files_in_iso(iso, relative_paths=True)}

    def read(name):
        entry = files[name.lower()]
        if entry['size'] > 4 * 1024 * 1024:
            raise ValueError('Unexpected fighter or sound script size')
        with iso.open('rb') as stream:
            stream.seek(entry['offset'])
            return stream.read(entry['size'])

    # Resolve through the SEM play commands. Script IDs are not sample
    # indices, and multiple scripts can play the same sample.
    folder = 'audio/us/' if language == 'English' else 'audio/'
    scripts = defaultdict(set)
    for call, sample in _samples(read(folder + 'smash2.sem')):
        if base <= sample < base + count:
            scripts[sample].add(call)
    actions = defaultdict(set)
    prefixes = {prefix for name, prefix in CHAR_PREFIXES.items() if resolve_character(name)[0] == canonical}
    for prefix in sorted(prefixes):
        fighter = FighterDat(read(f'Pl{prefix}.dat'))
        for action in fighter.actions:
            if action.motion:
                for call in _calls(fighter, action):
                    actions[call].add(_motion(action))

    # m-ex supplies English names. Map Japanese samples by common script
    # IDs only, since the languages can have different counts and order.
    english = defaultdict(set)
    if language != 'English':
        bank = read('audio/us/' + resolve_character(canonical)[1])
        first = struct.unpack_from('>I', bank, 12)[0]
        for call, sample in _samples(read('audio/us/smash2.sem')):
            english[call].add(sample - first)
    result = {}
    for sample, calls in scripts.items():
        uses = sorted(set().union(*(actions[call] for call in calls)))
        indices = set().union(*(english[call] for call in calls))
        result[sample] = (sorted(calls), uses, next(iter(indices)) if len(indices) == 1 else None)
    return result


def _label(name, uses, index):
    if uses:
        return ', '.join(uses)
    if name.startswith('se_call_'):
        return 'Crowd chant'
    token = re.fullmatch(r'([a-z]+)([0-9]*)', name.lower().split('_')[-1])
    if token and token[1] in _TERMS:
        return f'{_TERMS[token[1]]} {token[2]}'.strip()
    return name or f'Sound {index + 1}'


def sound_clips(canonical, language, original, count, names):
    base = struct.unpack_from('>I', original, 12)[0]
    iso = skin_sounds.known_vanilla_iso()
    labels = {}
    if iso:
        try:
            labels = _disc_labels(iso, iso.stat().st_mtime_ns, canonical, language, base, count)
        except (OSError, ValueError, KeyError, IndexError, struct.error):
            logger.warning('Could not read move labels for %s', canonical, exc_info=True)
    clips = []
    for i in range(count):
        scripts, uses, english = labels.get(base + i, ([], [], None))
        j = i if language == 'English' else english
        name = names[j] if j is not None and 0 <= j < len(names) else ''
        name = name if isinstance(name, str) else ''
        group = 'Voices' if name.startswith('v_') else 'Effects' if name.startswith('se_') else 'Other sounds'
        clips.append(dict(index=i, sample=base + i, scripts=scripts, group=group,
                          id=name, name=_label(name, uses, i)))
    return clips
