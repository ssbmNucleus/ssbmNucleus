"""Project shelf job cleanup, Vanilla cover art and the shared xdelta decoder."""
from tests.paths import BACKEND
import io
import os
import struct
import sys
import time
from pathlib import Path

import pytest
from flask import Flask

sys.path.insert(0, str(BACKEND))

from core import jobs  # noqa: E402
from play import adding, shelf  # noqa: E402
from tests.backend.test_play_shelf import stub_info  # noqa: E402

UI_KEY = 'window-only-key'
WINDOW = {'X-Nucleus-UI-Key': UI_KEY}
RED = 0xFC00            # RGB5A3, opaque: r=31 g=0 b=0


def _disc(path: Path, *, game_id=b'GALE01', banner=True):
    """A tiny GameCube disc: header, a two-entry FST, and opening.bnr when `banner`."""
    names = b'opening.bnr\0'
    bnr = b'BNR1' + b'\0' * 0x1C + struct.pack('>H', RED) * (96 * 32) + b'\0' * 0x140
    fst_off = 0x2000
    fst = bytearray()
    fst += struct.pack('>BxxxII', 1, 0, 2)                      # root: 2 entries
    file_off = 0x3000
    fst += struct.pack('>I', 0)[0:1] + (0).to_bytes(3, 'big') + struct.pack('>II', file_off, len(bnr))
    fst += names
    data = bytearray(file_off + len(bnr))
    data[0:6] = game_id
    if banner:
        struct.pack_into('>II', data, 0x424, fst_off, len(fst))
        data[fst_off:fst_off + len(fst)] = fst
        data[file_off:file_off + len(bnr)] = bnr
    path.write_bytes(bytes(data))
    return path


@pytest.fixture
def play(tmp_path, monkeypatch):
    root = tmp_path / 'play'
    monkeypatch.setattr(shelf, 'play_root', lambda: root)
    monkeypatch.setattr(jobs, '_root_override', tmp_path / 'jobs')
    monkeypatch.setenv('NUCLEUS_UI_APPROVAL_KEY', UI_KEY)
    stub_info(monkeypatch)
    return root


def _wait(job_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        record = jobs.get(job_id)
        if record and record['status'] in ('done', 'failed', 'cancelled'):
            return record
        time.sleep(0.05)
    raise AssertionError(f'job {job_id} did not end')


def _games(play):
    folder = play / shelf.GAMES_DIR
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


# --------------------------------------------------------------------------- the job

def test_cleanup_removes_only_a_reserved_folder(play):
    entry_id, folder = shelf.reserve()
    (folder / 'unfinished.dat').write_bytes(b'half')
    assert adding._clean_add('reserved', entry_id) is None
    assert not folder.exists()
    stored_id, stored_folder = shelf.reserve()
    shelf.add({'id': stored_id, 'name': 'Kept', 'disc': {'kind': 'owned'}})
    adding._clean_add('reserved', stored_id)         # stored after all: kept
    assert stored_folder.is_dir()
    adding._clean_add('reserved', '../../escape')    # not an id this store makes: ignored


def test_banner_picture_refuses_other_files():
    assert adding.banner_picture(b'') is None
    assert adding.banner_picture(b'XXXX' + b'\0' * 0x2000) is None


# --------------------------------------------------------------------------- the route

@pytest.fixture
def web(play):
    from play.routes.play import play_bp
    app = Flask(__name__)
    app.register_blueprint(play_bp)
    return app.test_client()


def test_vanilla_shows_the_banner_of_your_own_disc(web, tmp_path, monkeypatch):
    from PIL import Image
    from play import launch
    monkeypatch.setattr(launch, 'retail_iso', lambda: None)
    vanilla = {e['id']: e for e in web.get('/api/play/shelf').get_json()['entries']}['vanilla']
    assert vanilla['hasCover'] is False                                   # no disc yet: the page draws one
    assert web.get('/api/play/shelf/vanilla/cover').status_code == 404
    disc = _disc(tmp_path / 'melee.iso')
    monkeypatch.setattr(launch, 'retail_iso', lambda: str(disc))
    data = web.get('/api/play/shelf').get_json()
    entries = {e['id']: e for e in data['entries']}
    assert entries['vanilla']['hasCover'] is True and entries['retail']['hasCover'] is False
    assert [e['name'] for e in data['entries']] == ['Nucleus Unlocked', 'Vanilla']
    assert not list(shelf.play_root().glob(adding.DISC_BANNER_GLOB))     # read only when asked for

    def cover():
        reply = web.get('/api/play/shelf/vanilla/cover')
        status, mimetype, data = reply.status_code, reply.mimetype, reply.data
        reply.close()                                    # send_file's handle: Windows keeps an open file
        return status, mimetype, data

    status, mimetype, served = cover()
    assert status == 200 and mimetype == 'image/png'
    with Image.open(io.BytesIO(served)) as picture:
        # Its own 96x32: the page scales it by whole pixels (an added game's banner cover is 6x).
        assert picture.size == (96, 32) and picture.convert('RGB').getpixel((1, 1)) == (255, 0, 0)
    kept = list(shelf.play_root().glob(adding.DISC_BANNER_GLOB))
    assert len(kept) == 1 and [p.name for p in shelf.play_root().iterdir()] == [kept[0].name]
    assert cover()[2] == served                                                 # kept, not read again
    os.utime(disc, ns=(time.time_ns(), time.time_ns() + 5_000_000_000))       # another disc: made again
    assert cover()[0] == 200
    assert len(list(shelf.play_root().glob(adding.DISC_BANNER_GLOB))) == 1 and not kept[0].exists()
    monkeypatch.setattr(launch, 'retail_iso', lambda: str(_disc(tmp_path / 'none.iso', banner=False)))
    assert web.get('/api/play/shelf/vanilla/cover').status_code == 404       # a disc without a banner
    assert web.get('/api/play/shelf/retail/cover').status_code == 404        # Nucleus Unlocked: drawn by the page


# --------------------------------------------------------------------------- shared xdelta decoder

class _Xdelta:
    """Stands in for xdelta3 (projects/install/xdelta.decode_patch): writes `disc` to the
    command's last argument and exits with `code`; with `hang`, runs until it is killed."""
    def __init__(self, monkeypatch, tmp_path):
        from projects.install import xdelta
        self.runs, self.code, self.hang, self.killed = [], 0, False, []
        self.disc = _disc(tmp_path / 'built.iso')
        monkeypatch.setattr(xdelta, 'require_xdelta_exe', lambda: 'xdelta3')
        monkeypatch.setattr(xdelta, 'own', lambda proc: proc)
        monkeypatch.setattr(xdelta.subprocess, 'Popen', self._popen)

    def _popen(self, command, **kwargs):
        self.runs.append([str(c) for c in command])
        assert Path(command[-3]).is_file() and Path(command[-2]).is_file()   # the disc and the patch are there
        Path(command[-1]).write_bytes(self.disc.read_bytes())
        runner = self

        class Process:
            returncode = None

            def poll(self):
                if runner.hang and not runner.killed:
                    return None
                self.returncode = runner.code if not runner.killed else 1
                return self.returncode

            def communicate(self):
                return b'', (b'bad patch data' if self.returncode else b'')

            def kill(self):
                runner.killed.append(True)

            def wait(self, timeout=None):
                return 1
        return Process()


def test_decode_patch_reports_progress_and_stops(tmp_path, monkeypatch):
    from projects.install import xdelta
    fake = _Xdelta(monkeypatch, tmp_path)
    source, patch = _disc(tmp_path / 'source.iso'), tmp_path / 'p.xdelta'
    patch.write_bytes(b'p')
    seen = []
    report = xdelta.building_progress(lambda f, d: seen.append((round(f, 2), d)), start=10, span=80)
    xdelta.decode_patch(source, patch, tmp_path / 'out.iso', progress=report)
    assert (tmp_path / 'out.iso').is_file()
    fake.hang = True
    with pytest.raises(jobs.Cancelled):
        xdelta.decode_patch(source, patch, tmp_path / 'out2.iso', should_stop=lambda: True)
    assert fake.killed
    fake.hang, fake.killed[:], fake.code = False, [], 3
    with pytest.raises(RuntimeError, match='Failed to build ISO: bad patch data'):
        xdelta.decode_patch(source, patch, tmp_path / 'out3.iso')
    report(0.5)
    report(0.5)
    assert seen[-1] == (0.5, 'Building ISO... 40%') and seen.count((0.5, 'Building ISO... 40%')) == 1


def _picture(size=(300, 200), color=(0, 0, 255), fmt='PNG'):
    from PIL import Image
    out = io.BytesIO()
    Image.new('RGB', size, color).save(out, format=fmt)
    return out.getvalue()


def test_a_cover_is_never_written_outside_the_entry_folder(play, tmp_path):
    winapi = pytest.importorskip('_winapi')
    entry_id, folder = shelf.reserve()
    outside = tmp_path / 'outside'
    outside.mkdir()
    folder.rmdir()
    winapi.CreateJunction(str(outside), str(folder))           # games/<id> now leads somewhere else
    try:
        with pytest.raises(shelf.ShelfError, match='not inside the Play folder'):
            shelf.write_cover({'id': entry_id}, shelf.encode_cover(_picture()))
        assert list(outside.iterdir()) == []
    finally:
        os.rmdir(folder)


def _symlink_or_skip(target, link):
    try:
        os.symlink(target, link)
    except OSError as e:                                  # Windows without symlink rights
        pytest.skip(f'cannot make a symlink here: {e}')


@pytest.mark.skipif(os.name != 'nt', reason='only Windows refuses to delete a read-only file or link')
def test_an_import_folder_goes_without_changing_what_its_links_point_to(play, tmp_path):
    play.mkdir(parents=True)
    work = adding.make_work()
    outside = tmp_path / 'outside.dat'
    outside.write_bytes(b'not the import')
    os.chmod(outside, 0o444)
    (work / 'copied.dat').write_bytes(b'a read-only copy')
    os.chmod(work / 'copied.dat', 0o444)
    link = work / 'link.dat'
    _symlink_or_skip(outside, link)
    os.chmod(link, 0o444, follow_symlinks=False)           # the link itself is read-only
    try:
        adding._clean_add('work', work.name)
        assert not work.exists()
        assert outside.read_bytes() == b'not the import' and not os.access(outside, os.W_OK)
    finally:
        os.chmod(outside, 0o666)


def test_only_an_import_folder_name_is_removed(play):
    for name in ('games', 'i1234567', 'i12345678x', 'I12345678'):
        folder = play / name
        folder.mkdir(parents=True)
        adding.remove_work(name)
        assert folder.is_dir(), name
    work = adding.make_work()
    adding.remove_work(work.name + '\n')
    assert work.is_dir()
    adding.remove_work(work.name)
    assert not work.exists()
