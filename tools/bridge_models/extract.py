"""Run from Blender with -- <directory containing the four V3 scenes> <output>."""
import bpy
import json
import gzip
from pathlib import Path
import sys

src, output = map(Path, sys.argv[-2:])
result = {}
for name in ('Girder', 'Cable', 'Rail', 'Kerch'):
    bpy.ops.wm.open_mainfile(filepath=str(src / (name + '.blend')))
    scene = bpy.context.scene
    parts = []
    objects = []
    for ob in scene.objects:
        if ob.type != 'MESH' or ob.name.startswith(('Water', 'Wake', 'Foam')):
            continue
        objects.append(ob)
        parts.append(dict(name=ob.name,
                          vertices=[[round(n, 5) for n in v.co] for v in ob.data.vertices],
                          faces=[[p.material_index, *p.vertices] for p in ob.data.polygons],
                          materials=[[m.name, *[round(n, 5) for n in m.diffuse_color[:3]]] for m in ob.data.materials],
                          frames=[]))
    for frame in (1, 15, 30, 45, *range(60, 145, 2)):
        scene.frame_set(frame)
        for ob, part in zip(objects, parts):
            part['frames'].append([int(ob.scale.x > .5), *[round(n, 6) for n in (*ob.location, *ob.rotation_euler)]])
    result[name.lower()] = parts
    print(name, len(parts))
output.write_bytes(gzip.compress(json.dumps(result, separators=(',', ':')).encode(), mtime=0))

