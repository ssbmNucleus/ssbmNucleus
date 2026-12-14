"""One Unlocked voice companion per Vault costume, stored inside its ZIP."""
import io
import struct
import wave
import zipfile
import zlib
from pathlib import Path

from core.atomic_archive import rewrite_zip_atomic
from shared.vanilla_extract.vanilla_refs import known_vanilla_iso, list_files_in_iso
from vault.importing.sound_banks import resolve_character, sounds_dir

MEMBER = 'voice.ssm'
SAMPLE_LIMIT = 640 * 1024
FILE_LIMIT = SAMPLE_LIMIT + 16 * 1024
TOO_LARGE = 'Too large for Unlocked. Use at most 640 KiB of samples and 656 KiB total.'


def read_bank(stream, *, vault_pack=False):
    data = stream.read(FILE_LIMIT + 1)
    if len(data) > FILE_LIMIT:
        raise ValueError(TOO_LARGE)
    # MexCLI can end a rebuilt bank 8 or 16 bytes short of the declared
    # 32-byte boundary. Complete the silent tail on the copy, never the Vault
    # original. Files supplied by the user must stand on their own.
    if vault_pack and len(data) >= 16:
        size, samples = struct.unpack_from('>II', data)
        missing = ((16 + size + 31) & ~31) + samples - len(data)
        if missing in (8, 16) and data.endswith(bytes(missing)) and len(data) + missing <= FILE_LIMIT:
            data += bytes(missing)
    return data


def companion(archive, *, required=False):
    banks = [i for i in archive.infolist() if not i.is_dir() and
             (i.filename.lower().endswith('.ssm') if required else i.filename == MEMBER)]
    if not banks and not required:
        return None
    if len(banks) != 1:
        raise ValueError('Choose a ZIP with exactly one fighter .ssm file.')
    member = banks[0]
    try:
        with archive.open(member) as stream:
            return read_bank(stream), member.comment.decode('utf-8', 'replace')[:100] or Path(member.filename).name
    except (zipfile.BadZipFile, EOFError, zlib.error) as exc:
        raise ValueError('Unreadable sound pack. The ZIP contains damaged audio.') from exc


def write_bank(archive, data, name):
    entry = zipfile.ZipInfo(MEMBER)
    entry.comment = Path(name).name[:100].encode('utf-8')
    archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)


def replace(path, pack):
    def rewrite(source, dest):
        for item in source.infolist():
            if item.filename != MEMBER:
                dest.writestr(item, source.read(item))
        if pack:
            write_bank(dest, *pack)

    rewrite_zip_atomic(path, rewrite)


def originals(character):
    """Use the actual language tables, including shared banks like Zelda/Sheik."""
    canonical, filename = resolve_character(character)
    if not canonical:
        raise ValueError("Choose a fighter with a vanilla sound bank.")
    iso = known_vanilla_iso()
    if iso:
        files = {f['name'].lower(): f for f in list_files_in_iso(iso, filename, relative_paths=True)}
        with iso.open('rb') as stream:
            for folder, language in [('audio/us/', 'English'), ('audio/', 'Japanese')]:
                entry = files.get(folder + filename)
                if entry and entry['size'] <= FILE_LIMIT:
                    stream.seek(entry['offset'])
                    yield language, stream.read(entry['size'])
    else:
        seeded = sounds_dir(canonical) / 'original.ssm'
        if seeded.is_file():
            with seeded.open('rb') as stream:
                yield 'English', read_bank(stream, vault_pack=True)


def layout(data):
    """Read the big-endian SSM table and bound every preview to real samples."""
    invalid = 'Unreadable fighter sound bank. Choose a complete ADPCM .ssm file.'
    if len(data) < 32:
        raise ValueError(invalid)
    size, samples, count, base = struct.unpack_from('>4I', data)
    offset = (16 + size + 31) & ~31
    if not 0 < count <= 4096 or not samples or offset >= len(data):
        raise ValueError(invalid)
    if samples > SAMPLE_LIMIT:
        raise ValueError(TOO_LARGE)
    present = min(samples, len(data) - offset)
    if samples - present >= 32:
        raise ValueError('Unreadable bank. The sample data is incomplete.')
    headers = data[offset:offset + present:8]
    at = 16
    rows = []
    for _ in range(count):
        if at + 8 > 16 + size:
            raise ValueError(invalid)
        channels, rate = struct.unpack_from('>II', data, at)
        at += 8
        if channels not in (1, 2) or not 4000 <= rate <= 48000 or at + 64 * channels > 16 + size:
            raise ValueError(invalid)
        rows.append((channels, rate, at))
        for _ in range(channels):
            looping, fmt, loop, end, start = struct.unpack_from('>HHIII', data, at)
            if (fmt or looping not in (0, 1) or start % 16 == 1 or not start < end < present * 2
                    or end % 16 < 2 or loop > end
                    or (looping and loop % 16 == 1)
                    or max(headers[start // 16:end // 16 + 1]) >= 128):
                raise ValueError(invalid)
            at += 64
    if at != 16 + size:
        raise ValueError(invalid)
    return (base, [r[0] for r in rows]), offset, rows


def match(character, data):
    identity, _, rows = layout(data)
    found = False
    for language, original in originals(character):
        found = True
        if identity == layout(original)[0]:
            return language, original, rows
    if not found:
        raise ValueError('Choose your vanilla Melee ISO in Settings to verify this pack.')
    raise ValueError(f'This bank does not match {character}. Choose a {resolve_character(character)[1]} '
                     'bank with the original sound IDs and channels.')


def preview(data, index):
    """Short mono audition from the first DSP channel. Never invoke a native
    converter on an uploaded bank or play indefinitely looping effects."""
    _, offset, rows = layout(data)
    if not 0 <= index < len(rows):
        raise ValueError('No such sound.')
    _, rate, at = rows[index]
    end, start = struct.unpack_from('>II', data, at + 8)
    coefficients = struct.unpack_from('>16h', data, at + 16)
    prev, older = struct.unpack_from('>hh', data, at + 52)
    pcm = bytearray()
    for pos in range(start, end + 1):
        if pos % 16 < 2:
            continue
        header = data[offset + (pos // 16) * 8]
        pair = (header >> 4) * 2
        if pair >= 16:
            raise ValueError('Cannot preview this sound.')
        byte = data[offset + pos // 2]
        nibble = byte & 15 if pos % 2 else byte >> 4
        delta = (nibble if nibble < 8 else nibble - 16) << (header & 15)
        prediction = (coefficients[pair] * prev + coefficients[pair + 1] * older + 1024) >> 11
        prev, older = max(-32768, min(32767, prediction + delta)), prev
        pcm.extend(struct.pack('<h', prev))
        if len(pcm) >= rate * 8:
            break
    out = io.BytesIO()
    with wave.open(out, 'wb') as wav:
        wav.setparams((1, 2, rate, 0, 'NONE', ''))
        wav.writeframes(pcm)
    return out.getvalue()
