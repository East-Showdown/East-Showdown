"""Raise only the 16 slagheap provinces. Use a snapshot from BEFORE this pass."""
from pathlib import Path
import argparse
import numpy as np
from PIL import Image
from scipy import ndimage as nd
from ground import noise, surface, patch_atlas, X, Y
from relief import relocate

INDEX = 24
TILE = 12


def spoil():
    rng = np.random.default_rng(1682)
    grain, rock, shale, earth = [noise(rng,s) for s in (.36, 1.3, 4, 14)]
    oxide = np.clip(.36+.30*earth+.18*shale, 0, 1)
    strata = np.sin((X*7+Y*19)*2*np.pi/512+shale*.91+earth*2.2)
    tone = grain*9+rock*10+shale*7+earth*4+strata*5
    rgb = [94,91,87]+oxide[:,:,None]*[37,13,-4]+tone[:,:,None]
    return surface(rgb, .18*grain+.38*rock+.64*shale+.25*strata, 47+5*rock, 26+6*grain)


def raise_tip(mask, old):
    # A single summit biased towards the widest dry part of the polygon.
    dist = nd.distance_transform_edt(mask)
    y,x = np.indices(mask.shape)
    cy,cx = nd.center_of_mass(mask)
    d = np.hypot(y-cy,x-cx)
    peak = np.unravel_index(np.argmax(dist-.20*d+.025*old), mask.shape)
    radius = np.hypot(y-peak[0],x-peak[1])
    depth = nd.gaussian_filter(dist,.72)
    profile = np.minimum(depth/depth[peak],1.)**.9 * np.exp(-.5*(radius/(dist[peak]*1.12))**2)
    rise = int(np.clip(round(5+6*dist[peak]),15,30))
    # Level minor pre-existing bumps under the slopes, preserving higher ground.
    target = old[peak]+rise
    delta = np.rint(profile*(target-old)).clip(0,rise).astype(np.uint8)
    delta[~mask] = 0
    assert delta[peak]==rise and target>old[mask].max()
    return delta, peak


def update_normals(original, delta):
    # Add the local slope in tangent space to retain sub-byte DEM details.
    reduced = delta.astype('f').reshape(1408,2,2304,2).mean((1,3))
    dy,dx = np.gradient(nd.gaussian_filter(reduced,.65),2.)
    mask = (dx!=0)|(dy!=0)
    n = original[mask].astype('f')/127.5-1.
    n /= n[:,2,None].clip(.01)
    n[:,0] -= dx[mask]*.265
    n[:,1] += dy[mask]*.265
    n /= np.linalg.norm(n,axis=1,keepdims=True)
    result = original.copy()
    result[mask] = np.rint(127.5*(n+1)).astype('uint8')
    return result


def build(source, out):
    if source.resolve()==out.resolve():
        raise ValueError('Separate source snapshot required')
    old = np.asarray(Image.open(source/'heightmap.bmp'))
    terrain = np.array(Image.open(source/'terrain.bmp'))
    assert not np.isin(terrain,[INDEX,7]).any(), 'Recheck palette and atlas reservation'
    rivers = np.asarray(Image.open(source/'rivers.bmp'))
    rgb = np.asarray(Image.open(source/'provinces.bmp'),dtype='i')
    codes = rgb[:,:,0]*65536 + rgb[:,:,1]*256 + rgb[:,:,2]
    delta = np.zeros_like(old)
    peaks = []
    for row in (source/'definition.csv').read_text(encoding='utf-8-sig').splitlines():
        if ';slagheap;' not in row:
            continue
        pid,r,g,b = map(int,row.split(';')[:4])
        code = r*65536+g*256+b
        y,x = np.where(codes==code)
        sy,sx = y.min()-3,x.min()-3
        box = np.s_[sy:y.max()+4,sx:x.max()+4]
        dry = (codes[box]==code)&(rivers[box]>=254)&(old[box]>=96)
        tip,(j,i) = raise_tip(dry,old[box])
        delta[box] += tip
        terrain[box][tip>=3] = INDEX
        peaks.append((pid, int(i+sx), int(j+sy), int(old[box][j,i]), int(tip[j,i])))
    assert len(peaks)==16 and all(15<=v[-1]<=30 for v in peaks)
    assert not delta[(old<96)|(rivers<254)].any()
    high = old+delta
    assert np.all(high>=old)
    normal = update_normals(np.asarray(Image.open(source/'world_normal.bmp')),delta)
    (out/'terrain').mkdir(parents=True,exist_ok=True)
    for name, data in [('heightmap.bmp',high[::-1]),('terrain.bmp',terrain[::-1]),
                       ('world_normal.bmp',normal[::-1,:,::-1])]:
        raw = (source/name).read_bytes()
        offset = int.from_bytes(raw[10:14],'little')
        assert len(raw)-offset==data.nbytes
        (out/name).write_bytes(raw[:offset]+data.tobytes())
    materials = {TILE:spoil()}
    for q in range(3):
        for channel, prefix in enumerate(('atlas','atlas_normal')):
            name = f'terrain/{prefix}{q}.dds'
            patch_atlas(source/name,out/name,materials,channel,q)
    for name in ('unitstacks.txt','buildings.txt'):
        (out/name).write_bytes(relocate((source/name).read_bytes(),old,high))
    for p in peaks:
        print(*p)
    return peaks


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('out',type=Path)
    args = parser.parse_args()
    build(args.source,args.out)
