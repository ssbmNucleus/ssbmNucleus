"""Decode Ultimate skeleton/animation files into the existing FK inspection format.

Requires the optional ssbh_data_py package. This preserves source bone tracks;
it does not retarget to a donor or reproduce game-script timing/materials.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from fighter_port.bvh_to_anim import write_anim
from fighter_port.provenance import fingerprint
from fighter_port.ultimate import animation_channels, skeleton_metadata


def decode(skeleton_path: Path, animation_path: Path, out: Path, allow_unbound=(), landmarks=None):
    try:
        import ssbh_data_py as ssbh
    except ImportError as exc:
        raise RuntimeError('Ultimate decoding requires the optional ssbh_data_py package') from exc
    skeleton_path, animation_path, out = Path(skeleton_path), Path(animation_path), Path(out)
    if out.exists() and any(out.iterdir()):
        raise ValueError('choose an empty output directory to preserve previous decodes')
    skeleton = ssbh.skel_data.read_skel(str(skeleton_path))
    animation = ssbh.anim_data.read_anim(str(animation_path))
    meta = skeleton_metadata(skeleton)
    needed = None
    if landmarks is not None:
        from fighter_port.rigmap import Rig
        meta['landmarks'] = landmarks
        Rig(meta)  # validate explicit bindings before writing anything
        # with explicit landmarks only those bones and what they hang from carry the pose across
        needed = set()
        for bone in landmarks.values():
            while bone is not None and bone not in needed:
                needed.add(bone)
                bone = meta['parent'][bone]
    end, channels, ignored = animation_channels(animation, meta['order'], allow_unbound, needed)
    out.mkdir(parents=True, exist_ok=True)
    rig_path, anim_path = out / 'source.joints.json', out / 'source.anim'
    rig_path.write_text(json.dumps(meta, indent=2), encoding='utf-8')
    write_anim(anim_path, end, channels, meta['order'])
    from importlib.metadata import version
    result = {'schema': 1, 'source': {'skeleton': fingerprint(skeleton_path), 'animation': fingerprint(animation_path)},
              'reader': {'package': 'ssbh_data_py', 'version': version('ssbh_data_py')},
              'output': {'rig': fingerprint(rig_path), 'animation': fingerprint(anim_path)},
              'bones': len(meta['order']), 'animated_bones': len(channels), 'final_frame_index': end,
              'ignored_groups': ignored,
              'limitations': ['raw animation times; game-script motion rates and cancellation are not applied',
                              'material/visibility tracks, helper constraints and physics are not evaluated',
                              'Euler baking preserves sampled frames; fractional-frame interpolation may differ']}
    result['code'] = fingerprint(Path(__file__))
    (out / 'decode.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('skeleton', type=Path)
    parser.add_argument('animation', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--allow-unbound', default='', help='explicit comma-separated animation nodes absent from the skeleton')
    parser.add_argument('--landmarks', type=Path, help='JSON mapping of semantic body landmarks to source bone names')
    args = parser.parse_args()
    print(json.dumps(decode(args.skeleton, args.animation, args.out,
                           tuple(n for n in args.allow_unbound.split(',') if n),
                           json.loads(args.landmarks.read_text()) if args.landmarks else None), indent=2))


if __name__ == '__main__':
    main()
