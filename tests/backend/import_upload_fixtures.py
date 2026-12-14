"""Upload fixtures for the unified archive import tests."""
import io
import zipfile

from flask import Flask

from vault.importing.unified import archive, menu_import
from vault.routes.import_unified import import_bp


def archive_client():
    app = Flask(__name__)
    app.register_blueprint(import_bp)
    return app.test_client()


def zip_upload(members):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w') as output:
        for name, payload in members.items():
            output.writestr(name, payload)
    data.seek(0)
    return data


def detect_fox_costumes(zip_path):
    """Use zipfile so compressed uploads must pass through normalization first."""
    with zipfile.ZipFile(zip_path, 'r') as zf:
        return [
            {
                'character': 'Fox',
                'color': name[:-4],
                'costume_code': name[:-4],
                'dat_file': name,
            }
            for name in zf.namelist()
            if name.startswith('Pl') and name.endswith('.dat')
        ]


def stub_other_import_kinds(monkeypatch):
    monkeypatch.setattr(archive, 'detect_stage_from_zip', lambda _p: [])
    monkeypatch.setattr(archive, 'import_vanilla_stage_dats',
                        lambda *_a, **_k: [])
    monkeypatch.setattr(archive, 'looks_like_icon_grid_zip', lambda _p: False)
    monkeypatch.setattr(archive, 'looks_like_pause_zip', lambda _p: False)
    monkeypatch.setattr(menu_import, 'looks_like_pause_zip', lambda _p: False)
    monkeypatch.setattr(archive, 'looks_like_percent_zip', lambda _p: False)
