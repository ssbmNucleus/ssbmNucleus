"""Run only inside the pinned Blender. Preserve the exporter's vertex order and skin controllers."""
import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import bpy
from mathutils import Matrix, Vector


def positions(geometry):
    coords = map(float, geometry.findtext('.//{*}source/{*}float_array').split())
    return list(zip(coords, coords, coords))


def change_mesh(geometry, edit, pivot):
    # HSDRaw's Y-up bind space. Keep even coincident vertices separate at UV/weight seams.
    array = geometry.find('.//{*}source/{*}float_array')
    vertices = positions(geometry)
    mesh = bpy.data.meshes.new(geometry.get('name'))
    mesh.from_pydata(vertices, [], [])
    mesh.transform(Matrix.Translation(pivot + Vector(edit['move'])) @
                   Matrix.Scale(edit['scale'], 4) @ Matrix.Translation(-pivot))
    array.text = ' '.join(str(c) for v in mesh.vertices for c in v.co)


if __name__ == '__main__':
    if bpy.app.version != (4, 3, 2):
        raise ValueError('Use Blender 4.3.2')
    folder = Path(sys.argv[-1])
    ET.register_namespace('', 'http://www.collada.org/2005/11/COLLADASchema')
    scene = ET.parse(folder / 'base/model.dae')
    geometries = scene.findall('.//{*}geometry')
    pivots = {}
    for edit in json.loads((folder / 'edits.json').read_text()):
        source = edit['pivot']
        if source not in pivots:
            verts = positions(geometries[source])
            pivots[source] = (Vector(map(min, zip(*verts))) + Vector(map(max, zip(*verts)))) / 2
        change_mesh(geometries[edit['index']], edit, pivots[source])
    scene.write(folder / 'edited.dae', encoding='utf-8', xml_declaration=True)
