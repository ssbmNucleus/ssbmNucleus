"""The damage HUD's sprite set (tracker/video/sprites.py `_derive_hud`): the
digits, percent sign and series emblems are found in IfAll's texture-swap
tracks and saved as grey = intensity, alpha = the texel's alpha (an I4
texel's alpha is its intensity). Synthetic tracks stand in for IfAll; the
real file only exists on the user's disc."""
from types import SimpleNamespace

from PIL import Image

from shared.rendering.datprobe import Image as GxImage
from tracker.video import sprites


def _ia4(w, h, value):
    """A w x h IA4 image whose every texel is `value` (high nibble alpha, low intensity)."""
    return GxImage(0, 0, w, h, 2, bytes([value]) * (w * h))


def _i4(w, h, nibble):
    return GxImage(0, 0, w, h, 0, bytes([nibble << 4 | nibble]) * (w * h // 2))


def test_hud_set_is_found_by_track_shape_and_saved_as_intensity_alpha(tmp_path, monkeypatch):
    tracks = {
        "DmgNum_scene_models": [
            SimpleNamespace(images=[_ia4(32, 36, 0xF0 | d) for d in range(10)]),   # digits 0-9
            SimpleNamespace(images=[_ia4(32, 24, 0x8F), _ia4(32, 24, 0x11)]),       # %, HP
        ],
        "DmgMrk_scene_models": [SimpleNamespace(images=[_i4(80, 64, 6)] * 16)],
    }
    monkeypatch.setattr(sprites, "_model_set_texanims", lambda dat, root: tracks[root])
    hud = sprites._derive_hud(object(), tmp_path)

    assert hud["digits"] == [f"hud_digit{d}.png" for d in range(10)]
    assert hud["digit_size"] == [32, 36] and hud["percent_size"] == [32, 24]
    assert len(hud["emblems"]) == 16 and hud["emblem_size"] == [80, 64]
    assert set(hud["frames"]) == set(hud["digits"] + [hud["percent"]] + hud["emblems"])

    digit7 = Image.open(tmp_path / "hud_digit7.png")
    assert digit7.getpixel((0, 0)) == (7 * 17, 7 * 17, 7 * 17, 255)
    assert Image.open(tmp_path / "hud_percent.png").getpixel((3, 3)) == (255, 255, 255, 8 * 17)
    # I4: the alpha is the intensity
    assert Image.open(tmp_path / "hud_emblem0.png").getpixel((5, 5)) == (102, 102, 102, 102)


def test_sprite_path_serves_the_hud_files(tmp_path, monkeypatch):
    out = tmp_path / "nucleome" / "sprites"
    out.mkdir(parents=True)
    (out / "hud_digit3.png").write_bytes(b"png")
    (out / "manifest.json").write_text(
        '{"version": %d, "hud": {"frames": ["hud_digit3.png"]}}' % sprites.SPRITES_VERSION, encoding="utf-8")
    assert sprites.sprite_path("hud_digit3.png", tmp_path) == out / "hud_digit3.png"
    assert sprites.sprite_path("hud_digit4.png", tmp_path) is None
