from tools.build.generate_extra_types import OUTPUT, render


def test_frontend_extra_types_match_the_backend_registry():
    assert OUTPUT.read_text(encoding='utf-8') == render(), (
        'Regenerate with python tools/build/generate_extra_types.py'
    )
