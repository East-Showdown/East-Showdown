"""Build the two forest cluster meshes used by trees.bmp and their canopy material."""
from pathlib import Path
import math
import struct
from io import BytesIO

import numpy as np
from PIL import Image
from build import prop, ROOT
from ground import noise, surface

DEST = ROOT/'gfx/models/mapitems/trees'


def mip_dds(image, path):
    chain = bytearray()
    while True:
        b = BytesIO()
        image.save(b, 'DDS', pixel_format='DXT5')
        chain.extend(b.getvalue()[128:] if chain else b.getvalue())
        if image.width == 1:
            break
        size = (image.width//2, image.height//2)
        image = Image.merge('RGBA', tuple(c.resize(size, Image.Resampling.BOX) for c in image.split()))
    struct.pack_into('<I', chain, 8, 0xA1007)
    struct.pack_into('<I', chain, 28, 10)
    struct.pack_into('<I', chain, 108, 0x401008)
    path.write_bytes(chain)


def material():
    rng = np.random.default_rng(3724)
    fine, leaves, branch, mass = [noise(rng, s) for s in (.65, 2.5, 6, 16)]
    y, x = np.mgrid[:512, :512].astype('f') % 256 - 127.5
    radius = np.hypot(x, y)/125
    angle = np.arctan2(y, x)
    twigs = np.sin(angle*12 + radius*8 + mass*1.6)
    shelter = np.clip(.86-radius**1.7, 0, 1)
    light = 35*shelter + 6*mass + 12*branch + 8*leaves + 5*fine + 6*twigs
    rgb = np.zeros((512, 512, 3), 'f')
    for i, colour in enumerate(((85,113,77), (72,102,76), (109,130,74), (121,137,87))):
        sx, sy = i%2*256, i//2*256
        rgb[sy:sy+256, sx:sx+256] = colour
    rgb += light[:, :, None]
    relief = 1.15*branch+.55*leaves+.12*fine+.52*twigs
    diffuse, normal = surface(rgb, relief, 255, 255)
    mip_dds(diffuse, DEST/'es_canopy.dds')
    mip_dds(normal, DEST/'es_canopy_normal.dds')
    Image.new('RGBA', (4, 4), (0, 0, 0, 255)).save(DEST/'es_canopy_spec.dds', pixel_format='DXT5')


def grove(mixed):
    rng = np.random.default_rng(611 if mixed else 401)
    points = []
    # Blue-noise spacing. All LODs use prefixes of the same sequence.
    for _ in range(37 if mixed else 40):
        batch = rng.uniform(-2.17, 2.17, (18, 2))
        if points:
            d2 = ((batch[:, None, :]-np.array(points)[None, :, :])**2).sum(axis=-1)
            point = batch[np.argmax(d2.min(axis=1))]
        else:
            point = batch[0]
        points.append(point)
    for x, z in points:
        pine = rng.random() < (.20 if mixed else .85)
        h = rng.uniform(.36, .62) * (1.0 if pine else .92)
        r = h * rng.uniform(.32, .43) * (1.0 if pine else 1.43)
        yield x, z, h, r, pine, rng.uniform(0, 2*math.pi), rng.random(), rng.integers(2) + (0 if pine else 2)


def mesh_level(trees, lod):
    points, normals, tangents, uv, tint, faces = [], [], [], [], [], []
    count = (len(trees), 29, 21, 13)[lod]
    sides = (6, 5, 4, 3)[lod]
    for x, z, h, rad, pine, angle, seed, variant in trees[:count]:
        rad *= (1.0, 1.08, 1.15, 1.22)[lod]
        h *= (1.0, .95, .86, .78)[lod]
        # Each top-down UV island contains one crown. The second UV is
        # constant per tree so wind direction/instance rotation can't stripe it.
        def vertex(fraction, radius, i, up):
            a = angle + i*2*math.pi/sides
            c, s = math.cos(a), math.sin(a)
            spread = radius * (1+.12*math.sin(a*3+seed*4)+.055*math.sin(a*2))
            y = h*fraction + h*radius*.057*math.cos(a*3+seed)
            points.append([x+c*rad*spread, y, z+s*rad*spread])
            side = math.sqrt(1-up*up)
            n = np.array([side*c, up, side*s])
            t = np.array([1., 0., 0.])-n[0]*n
            normals.append(n)
            tangents.append([*(t/np.linalg.norm(t)), 1])
            uv.append([.25+.5*(variant%2)+.221*c*radius, .25+.5*(variant//2)+.221*s*radius])
            tint.append([seed, (.25 if pine else .75)+.36*(seed-.5)])

        top = len(points)
        vertex(1, 0, 0, 1)
        rings = [(.04, 1., .43 if pine else .52)]
        if lod == 0:
            rings = [(.56, .61, .66), (.015, 1., .33)] if pine else [(.63, .87, .78), (.04, 1., .31)]
        for k, (fraction, radius, up) in enumerate(rings):
            start = len(points)
            for i in range(sides):
                vertex(fraction, radius, i, up)
                a, b = start+i, start+(i+1)%sides
                if k == 0:
                    faces.append((top, b, a))
                else:
                    faces.extend([(a-sides, b-sides, a), (a, b-sides, b)])

    p = np.array(points)
    tri = np.array(faces)
    a, b, c = p[tri].transpose(1, 0, 2)
    assert np.all((np.cross(b-a, c-a)*np.array(normals)[tri[:, 0]]).sum(1)>0)
    assert tri.min() == 0 and tri.max() == len(points)-1
    assert np.allclose(np.linalg.norm(normals, axis=1), 1)
    obj = b'[[esGrove'+str(lod).encode()+b'\0'+prop('lod', 'i', [lod])+b'[[[mesh\0'
    for name, values in [('p', points), ('n', normals), ('ta', tangents), ('u0', uv), ('u1', tint), ('tri', faces)]:
        obj += prop(name, 'i' if name=='tri' else 'f', values)
    obj += b'[[[[aabb\0'+prop('min', 'f', p.min(0))+prop('max', 'f', p.max(0))
    obj += b'[[[[material\0'+prop('shader', 's', 'PdxMeshAdvancedSnow')
    for name, suffix in [('diff',''), ('n','_normal'), ('spec','_spec')]:
        obj += prop(name, 's', 'es_canopy'+suffix+'.dds')
    print(lod, count, 'trees', len(faces), 'triangles')
    return obj


if __name__ == '__main__':
    DEST.mkdir(exist_ok=True, parents=True)
    material()
    for mixed in (False, True):
        trees = list(grove(mixed))
        data = b'@@b@'+prop('pdxasset', 'i', [1, 0])+b'[object\0'+prop('loddist', 'f', [0, 82, 159, 250])
        data += b''.join(mesh_level(trees, i) for i in range(4))+b'[locator\0'
        (DEST/('forest_dunge_blend.mesh' if mixed else 'forest_dunge.mesh')).write_bytes(data)
