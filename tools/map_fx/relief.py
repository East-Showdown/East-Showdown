"""Compile HOI4 topography from a pre-relief map snapshot and cached Terrarium tiles."""
import argparse
from pathlib import Path
import re
import numpy as np
from PIL import Image
from scipy import ndimage as nd

ROOT = Path(__file__).resolve().parents[2]


def elevation(cache, shape):
    # Web Mercator, z8. Pixel fit to the mod's VP centroids refined using
    # negative topographic position along the mapped river network.
    grid = np.empty((4096, 6400), np.float32)
    for y in range(79, 95):
        for x in range(140, 165):
            with Image.open(cache / f'{x}_{y}.png') as tile:
                r, g, b = np.asarray(tile.convert('RGB'), np.float32).transpose(2, 0, 1)
            i, j = 256*(y-79), 256*(x-140)
            grid[i:i+256, j:j+256] = (r-128)*256 + g + b/256
    return nd.affine_transform(grid, np.diag([1.24545, 1.24218]), offset=[221.06, 198.65],
                               output_shape=shape, order=1, mode='nearest')


def smooth(a):
    x = np.clip(a, 0, 1)
    return x*x*(3-2*x)


def relief(old, terrain, dem):
    # Leave the water, shores, narrow bridge islands, frame and fixed-height
    # Kyiv model intact. Ease changes over a buffer outside each mask.
    fixed = (old < 96) | (terrain == 15)
    fixed[:4] = fixed[-4:] = True
    fixed[:, :4] = fixed[:, -4:] = True
    dist = nd.distance_transform_edt(~fixed).astype('f')
    weight = smooth((dist-5)/24)
    kyiv = np.zeros_like(fixed)
    kyiv[1295:1366, 1801:1873] = True
    weight *= smooth(nd.distance_transform_edt(~kyiv).astype('f')/25)
    urban = np.zeros_like(fixed)
    lights = (ROOT/'common/scripted_effects/ES_city_lights.txt').read_text()
    for x, z, r in re.findall(r'x = (\d+) y = (\d+) z = [\d.]+ scale = (\d+)', lights):
        x, y, r = int(x), old.shape[0]-1-int(z), int(r)
        # Only smooth occupied blocks. Pinning whole cities to sea level cuts
        # artificial craters into the uplands.
        block = np.s_[y-r:y+r+1, x-r:x+r+1]
        urban[block] = np.isin(terrain[block], (13, 23))
    city_weight = 1-smooth((nd.distance_transform_edt(~urban).astype('f')-1)/12)

    # Soft vertical compression for the Carpathians and Caucasus. Preserve
    # valley and ridge profiles even within low rolling terrain.
    base = nd.gaussian_filter(np.clip(dem, -25, 4500), 1.22)
    regional = nd.gaussian_filter(base, 15)
    local = np.clip(base-regional, -120, 120)
    target = 101.5 + 0.077*base + 0.109*local
    target = np.maximum(target, 98.5)
    target = np.minimum(target, 164) + 78*(1-np.exp(-np.maximum(target-164, 0)/78))
    # Keep some of the artists' original mountain contours.
    target += (old-target)*0.24*smooth((old.astype('f')-112)/55)
    target += 0.85*city_weight*(nd.gaussian_filter(target, 10)-target)
    out = old + weight*(target-old)
    packed = np.rint(out).astype(np.uint8)
    assert np.array_equal(old < 96, packed < 96)
    assert np.all(old[dist <= 5] == packed[dist <= 5])
    assert np.all(old[kyiv] == packed[kyiv])
    return packed, out


def normals(surface):
    # HOI4 swizzles R,B,G into world X,Y,Z. BMP rows run north to south.
    reduced = surface.reshape(1408, 2, 2304, 2).mean((1, 3))
    dy, dx = np.gradient(nd.gaussian_filter(reduced, .65), 2.)
    n = np.stack((-dx*.265, dy*.265, np.ones_like(dx)), axis=-1)
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    return np.rint(127.5*(1+n)).astype(np.uint8)


def relocate(raw, old, new):
    # Sample the delta between pixel centres, preserving existing manual offsets.
    rows = [line.split(b';') for line in raw.splitlines(keepends=True)]
    items = [r for r in rows if len(r) >= 6]
    x, y, z = np.array([row[2:5] for row in items], float).T
    delta = (new.astype('f')-old)[::-1]
    dy = nd.map_coordinates(delta, [z-.5, x-.5], order=1, mode='nearest')/10.
    for i in np.flatnonzero(dy):
        items[i][3] = f'{y[i]+dy[i]:.2f}'.encode()
    print(len(items), 'anchors,', np.count_nonzero(dy), 'updated heights')
    return b''.join(b';'.join(r) for r in rows)


def compile_map(source, cache, out):
    if source.resolve() == out.resolve():
        raise ValueError('Keep the pre-relief source separate from the generated map')
    original = np.asarray(Image.open(source/'heightmap.bmp'))
    terrain = np.asarray(Image.open(source/'terrain.bmp'))
    assert original.shape == terrain.shape == (2816, 4608)
    h, continuous = relief(original, terrain, elevation(cache, original.shape))
    out.mkdir(exist_ok=True, parents=True)
    # Retain the game's exact BMP headers, including the elevation palette.
    for name, data in [('heightmap.bmp', h[::-1]), ('world_normal.bmp', normals(continuous)[::-1, :, ::-1])]:
        src = (source/name).read_bytes()
        offset = int.from_bytes(src[10:14], 'little')
        assert len(src)-offset == data.nbytes
        (out/name).write_bytes(src[:offset] + data.tobytes())
    for name in ('unitstacks.txt', 'buildings.txt'):
        (out/name).write_bytes(relocate((source/name).read_bytes(), original, h))
    for a in (original, h):
        print('Height 103: %.2f%%, land P10/50/90:' % (100*np.mean(a == 103)),
              np.percentile(a[a>=96], [10, 50, 90]))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('cache', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    compile_map(args.source, args.cache, args.out)
