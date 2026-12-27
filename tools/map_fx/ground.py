"""Generate seamless ground materials. Keep other atlas tiles bit-identical in BC3."""
from io import BytesIO
from pathlib import Path
import argparse
import numpy as np
from scipy import ndimage as nd
from scipy.spatial import cKDTree
from PIL import Image

N = 512
Y, X = np.mgrid[:N, :N].astype('f')


def noise(rng, sigma):
    a = rng.standard_normal(X.shape).astype('f')
    a = nd.gaussian_filter(a, sigma, mode='wrap')
    return a / a.std()


def unit(a):
    return np.clip(a, 0, 1)


def surface(rgb, height, gloss, spec):
    # Compute the tangent-space gradient on the same periodic grid as the albedo.
    derivatives = [(np.roll(height, 1, axis=i)-np.roll(height, -1, axis=i))*.5 for i in (1, 0)]
    n = np.stack([*derivatives, np.ones_like(height)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    def rgba(colour, alpha):
        return Image.fromarray(np.dstack((colour, alpha+0*height)).clip(0, 255).round().astype('uint8'))
    return rgba(rgb, gloss), rgba(127.5*(n+1), spec)


def steppe():
    rng = np.random.default_rng(371)
    # Oblique farm belts. An integer transform keeps all four edges periodic.
    broad = noise(rng, 32)
    grain = noise(rng, .45)
    fine = noise(rng, 1.5)
    clumps = noise(rng, 5)
    u = ((2*X+Y) + 13*broad + 2*clumps) / N
    v = ((2*Y-X) + 6*noise(rng, 42) + .65*fine) / N
    # A second, smaller field system follows a different access road. Vary
    # its outline softly to break up the rows at strategic zoom.
    district = unit(.5 + 2.0*noise(rng, 49) + .18*clumps)
    rows = 6
    row = np.floor(v*rows).astype(int) % rows
    s = u * np.array([3, 4, 2, 3, 4, 3])[row] + rng.random(rows)[row]
    col = np.floor(s).astype(int) % np.array([3, 4, 2, 3, 4, 3])[row]
    field = row*4 + col
    crop = np.array([[139,151,101], [162,161,111], [146,155,111], [156,156,119],
                     [142,151,115], [171,166,124], [136,150,105], [153,158,116]])
    rgb = crop[rng.integers(len(crop),size=24)[field]].astype('f')
    u2 = (3*X-2*Y+11*broad)/N
    v2 = (3*Y+2*X+7*noise(rng, 31))/N
    j = np.floor(v2*5).astype(int) % 5
    p = u2*3+rng.random(5)[j]
    alternate = j*3+(np.floor(p).astype(int) % 3)
    rgb += (crop[rng.integers(len(crop),size=15)[alternate]]-rgb)*district[:, :, None]
    furrows = np.sin(2*np.pi*(u*51+v*rng.integers(0, 4, 24)[field]))
    edges = np.minimum(abs((s+.5)%1-.5)*69, abs((v*rows+.5)%1-.5)*38)
    edges2 = np.minimum(abs((p+.5)%1-.5)*47, abs((v2*5+.5)%1-.5)*29)
    edges += (edges2-edges)*district
    hedge = unit(1.35-edges*.92) * unit(.53+.42*clumps+.18*fine)
    paths = unit(.8-edges*1.3) * (1-hedge)
    fallow = unit(.4*broad+.28*noise(rng, 14)-.18)
    rgb += (4*broad+5.5*clumps+5*fine+4*grain+2.4*furrows-32*hedge+19*paths)[:, :, None]
    rgb += fallow[:, :, None] * [8, 3, 9]
    h = .085*grain+.21*fine+.4*clumps+.07*furrows+.45*hedge-.22*paths
    return surface(rgb, h, 60+6*clumps, 54+5*grain)


def forest(dense):
    rng = np.random.default_rng(856 if dense else 934)
    grain, leaves, grove, broad = [noise(rng, s) for s in (.38, 1.1, 6, 23)]
    # Individual crowns, clearings and a floor of shrubs, with periodic seams.
    centres = rng.random((4400 if dense else 3400, 2))*N
    query = np.stack((X+leaves*.42, Y+grain*.34), -1) % N
    d, index = cKDTree(centres, boxsize=N).query(query)
    radius = rng.uniform(3.8, 7.2, len(centres))[index]
    crown = np.sqrt(unit(1-(d/radius)**2))
    patch = unit((1.20 if dense else .82)+.33*broad+.23*grove)
    canopy = patch*crown
    variation = rng.standard_normal(len(centres))[index]
    floor = np.array([91, 102, 67]) if dense else np.array([118, 125, 83])
    sun = np.array([91, 118, 83]) if dense else np.array([118, 141, 88])
    rgb = floor + (sun-floor)*canopy[:, :, None]
    value = (crown-.66)*45*patch + 10*variation*canopy + 7*grove + 4*broad + 9*leaves + 6*grain
    rgb = rgb + value[:, :, None] + (variation*canopy)[:, :, None]*[5, 1, -4]
    return surface(rgb, .95*canopy+.15*leaves+.08*grain, 48+9*canopy, 27+10*crown)


def patch_atlas(src, dst, materials, channel, quality):
    # BC3 stores whole 4x4 blocks. No decoding/recompression of the city,
    # hill, marsh or mountain materials. Keep the shared sub-4px tail.
    data = bytearray(src.read_bytes())
    assert data[:4] == b'DDS ' and data[84:88] == b'DXT5'
    offset = 128
    width = 2048 >> quality
    while width >= 16:
        tile = width // 4
        stride = 4*width
        for idx, pair in materials.items():
            image = pair[channel]
            level = image
            # Pillow integrates RGBA as premultiplied opacity when resizing.
            # Gloss and specular are independent channels.
            if tile != N:
                level = Image.merge('RGBA', tuple(c.resize((tile, tile), Image.Resampling.BOX) for c in image.split()))
            stream = BytesIO()
            level.save(stream, 'DDS', pixel_format='DXT5')
            blocks = stream.getvalue()[128:]
            assert len(blocks) == tile*tile
            y, x = divmod(idx, 4)
            pitch = tile*4
            for r in range(tile//4):
                start = offset + (r+y*(tile//4))*stride + x*pitch
                data[start:start+pitch] = blocks[r*pitch:(r+1)*pitch]
        offset += width*width
        width //= 2
    assert offset+64+3*16 == len(data)
    dst.write_bytes(data)


def build(source, out):
    out.mkdir(parents=True, exist_ok=True)
    materials = {1:steppe(), 4:forest(True), 5:forest(False)}
    for i in range(3):
        for channel, prefix in enumerate(('atlas', 'atlas_normal')):
            name = f'{prefix}{i}.dds'
            patch_atlas(source/name, out/name, materials, channel, i)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    build(args.source, args.out)
