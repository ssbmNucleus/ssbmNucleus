import pytest

from vault.routes import storage_costumes


@pytest.fixture
def reveal_fixture(vault):
    skin = {'id': 'blue-skin', 'filename': 'PlFxBu.zip'}
    metadata = {
        'characters': {'Fox': {'skins': [skin, {'id': 'group', 'type': 'folder'}]}},
        'custom_characters': [{'slug': 'custom-fighter', 'added_skins': [skin], 'costume_meta': [skin]}],
    }
    client = vault.client(storage_costumes, 'storage_costumes_bp')

    def reveal(character='Fox', skin_id=skin['id'], **extra):
        vault.write(metadata)
        return client.get('/api/mex/storage/costumes/reveal', query_string={
            'character': character, 'skinId': skin_id, **extra,
        })

    return vault.storage, skin, reveal


@pytest.mark.parametrize('character', ['Fox', 'custom_characters/custom-fighter/skins',
                                       'custom_characters/custom-fighter/costumes'])
def test_reveals_catalog_zip(reveal_fixture, character):
    root, skin, reveal = reveal_fixture
    target = root / character / skin['filename']
    target.parent.mkdir(parents=True)
    target.touch()

    response = reveal(character, path=str(root.parent / 'outside.zip'))

    assert response.status_code == 200
    assert response.get_json() == {'success': True, 'path': str(target.resolve())}


@pytest.mark.parametrize('skin_id', ['unknown', 'group', 'blue-skin'])
def test_missing_skin_or_zip_has_no_target(reveal_fixture, skin_id):
    root, _, reveal = reveal_fixture
    (root / 'Fox').mkdir()
    (root / 'Fox' / 'unknown.zip').touch()
    (root / 'Fox' / 'group.zip').touch()

    response = reveal(skin_id=skin_id)

    assert response.status_code == 404
    assert 'path' not in response.get_json()


@pytest.mark.parametrize('filename', ['../../outside.zip', r'..\..\outside.zip', r'\\host\share\skin.zip'])
def test_refuses_unsafe_catalog_filename(reveal_fixture, filename):
    _, skin, reveal = reveal_fixture
    skin['filename'] = filename

    response = reveal()

    assert response.status_code == 400
    assert 'path' not in response.get_json()


def test_refuses_zip_link_outside_vault(reveal_fixture):
    root, skin, reveal = reveal_fixture
    outside = root.parent / 'outside.zip'
    outside.touch()
    (root / 'Fox').mkdir()
    try:
        (root / 'Fox' / skin['filename']).symlink_to(outside)
    except OSError as exc:
        if getattr(exc, 'winerror', None) != 1314:
            raise
        pytest.skip('Windows requires permission to create symlinks')

    response = reveal()

    assert response.status_code == 400
    assert 'path' not in response.get_json()
