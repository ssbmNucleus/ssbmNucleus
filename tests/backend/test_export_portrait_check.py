"""The export's safety net (issue 71): a costume slot with no portrait is named in
the export's warnings (logged as "Export warning: ..."), and the export goes on."""
import json

from projects.install import export_job


def _project(tmp_path, fighters):
    project = tmp_path / 'project.mexproj'
    project.write_text('{}')
    folder = tmp_path / 'data' / 'fighters'
    folder.mkdir(parents=True)
    for index, (name, costumes) in enumerate(fighters):
        (folder / f'{index:03}.json').write_text(json.dumps({'name': name, 'costumes': costumes}))
    return project


def _costume(file, csp):
    return {'file': {'fileName': file}, 'csp': csp}


def test_a_slot_with_no_portrait_is_named_in_the_export_warnings(tmp_path):
    project = _project(tmp_path, [
        ('Fox', [_costume('PlFxNr.dat', 'csp/fox0.png'), _costume('PlFxGrMod.dat', None)]),
        ('Nana', [_costume('PlNnNr.dat', None)]),           # never on the character select
        ('Master Hand', [_costume('PlMh.dat', None)]),      # no portrait anywhere: no CSS slot
        ('Falco', [_costume('PlFcNr.dat', 'csp/falco0.png')]),
    ])
    assert export_job.slots_without_portrait(project) == [
        "Fox costume 2 (PlFxGrMod.dat) has no portrait; the game will show Mario's first "
        "portrait for it. Replace or re-add that costume."]


def test_a_project_where_every_slot_has_a_portrait_warns_of_nothing(tmp_path):
    project = _project(tmp_path, [('Fox', [_costume('PlFxNr.dat', 'csp/fox0.png')])])
    assert export_job.slots_without_portrait(project) == []
