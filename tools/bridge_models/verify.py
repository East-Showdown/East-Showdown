"""Offline checks of generated bridges, including the actual mesh and animation data."""
import struct
import sys

import numpy as np
from PIL import Image

from build import BASE, DECK_HEIGHT, LANDING_HEIGHT, DEST, ROOT, CLIPS, UV, placements, ramp, clearance
sys.path.insert(0, str(ROOT/'tools/focus_queue'))
import pdx


def read(path):
    data=path.read_bytes()
    assert data[:4]==b'@@b@'
    i=4
    node=''
    fields={}
    while i<len(data):
        if data[i]==91:
            j=data.index(0,i)
            node=data[i:j].decode()
            i=j+1
            continue
        assert data[i]==33
        k=data[i+1]
        key=data[i+2:i+2+k].decode()
        tag,n=struct.unpack_from('<cI',data,i+2+k)
        i+=7+k
        if tag==b's':
            size=struct.unpack_from('<I',data,i)[0]
            i+=4
            v=data[i:i+size-1].decode()
            i+=size
        else:
            v=np.frombuffer(data,'<'+tag.decode(),n,i)
            assert np.isfinite(v).all()
            i+=4*n
        fields[node,key]=v
    assert i==len(data)
    return fields


def parse(file):
    source=(ROOT/file).read_text(encoding='utf-8-sig')
    depth=0
    for token,_,_ in pdx.tokenize(source):
        depth+=(token=='{')-(token=='}')
        assert depth>=0,file
    assert depth==0,file
    return pdx.parse(source)


def named(nodes,key):
    matches=pdx.get_all(nodes,key)
    out={pdx.val(n.value,'name'):n.value for n in matches}
    assert len(out)==len(matches)
    return out


def poses(anim,nb):
    assert anim['[info','j'][0]==nb
    nf=anim['[info','sa'][0]
    t=anim['[samples','t'].reshape(nf,nb-1,3)
    q=anim['[samples','q'].reshape(nf,nb-1,4)
    assert np.allclose(np.linalg.norm(q,axis=2),1,atol=1e-5)
    for j in range(nb-1):
        assert np.array_equal(t[0,j],anim[f'[[s{j}','t'])
        assert np.array_equal(q[0,j],anim[f'[[s{j}','q'])
    return np.concatenate([t,q],axis=2)


def transform(p,bones,pose):
    frame=pose[bones-1]
    v=frame[:,3:6]
    return p+2*np.cross(v,np.cross(v,p)+frame[:,6:7]*p)+frame[:,:3]


def assets():
    entities=named(parse('gfx/entities/es_bridges.asset'),'entity')
    meshes=named(parse('gfx/entities/es_bridges.gfx')[0].value,'pdxmesh')
    animations=named(parse(DEST/'es_bridges.asset'),'animation')
    spawn=parse('common/scripted_effects/ES_bridge_placements.txt')[0].value
    entries={int(pdx.val(n.value,'id')):n.value for n in spawn}
    assert len(spawn)==len(entries)==26
    assert len(meshes)==len(entities)==26 and len(animations)==len(meshes)*9
    m=Image.open(ROOT/'map/provinces.bmp').convert('RGB')
    height=Image.open(ROOT/'map/heightmap.bmp')
    terrain=np.asarray(height,dtype=float)[::-1]
    island_edges=[]
    grounded=0
    def ground(x,z):
        # Interpolate heights between pixel centres, including mixed shore pixels.
        i,j=int(x-.5),int(z-.5)
        a,b=x-.5-i,z-.5-j
        return ((1-b)*((1-a)*terrain[j,i]+a*terrain[j,i+1])
                +b*((1-a)*terrain[j+1,i]+a*terrain[j+1,i+1])-95)*.1
    colors={tuple(map(int,r.split(';')[1:4])):int(r.split(';')[0]) for r in
            (ROOT/'map/definition.csv').read_text(encoding='utf-8-sig',errors='ignore').splitlines()
            if r.split(';')[0].isdigit()}
    def pixel(pos):
        return int(pos[0]),m.height-1-int(pos[1])
    for hp,rule,model,start,end,width,banks,eid in placements():
        ent=entries[eid]
        center=np.array([float(pdx.val(ent,k)) for k in ['x','y']])
        assert pdx.val(ent,'rotation')=='0' and height.getpixel(pixel(center))<95
        definition=entities[pdx.val(ent,'entity')]
        mesh=meshes[pdx.val(definition,'pdxmesh')]
        raw=read(ROOT/pdx.val(mesh,'file'))
        for k in ('diff','spec','n'):
            Image.open(DEST/raw['[[[[material',k]).load()
        p=raw['[[[mesh','p'].reshape(-1,3)
        ix=raw['[[[[skin','ix'].reshape(-1,4)[:,0]
        tri=raw['[[[mesh','tri'].reshape(-1,3)
        assert tri.min()==0 and tri.max()<len(p)<65536
        assert len(ix)==len(p) and ix.min()==1 and ix.max()<63
        assert np.allclose(raw['[[[[skin','w'].reshape(-1,4).sum(1),1)
        assert np.allclose(np.linalg.norm(raw['[[[mesh','n'].reshape(-1,3),axis=1),1)
        states=named(entities[pdx.val(definition,'clone')],'state') if pdx.val(definition,'clone') else named(definition,'state')
        assert set(states)=={f'hp{i}' for i in range(9)}
        mats={}
        for n in pdx.get_all(mesh,'animation'):
            key=pdx.val(n.value,'id')
            anim=animations[pdx.val(n.value,'type')]
            mats[key]=poses(read(DEST/pdx.val(anim,'file')),int(ix.max())+1)
        assert set(mats)==set(CLIPS)
        for i,target in [(6,4),(7,5),(8,5)]:
            clip=mats[pdx.val(states[f'hp{i}'],'animation')]
            assert pdx.val(states[f'hp{i}'],'next_state')==f'hp{target}'
            assert np.allclose(clip[-1],mats[f'hp{target}'][0])
            assert not np.allclose(clip[0],clip[-1])
        assert np.allclose(mats['collapse'][0],mats['hp4'][0])
        assert len({mats[f'hp{i}'][0].tobytes() for i in range(6)})==6
        intact=transform(p,ix,mats['hp0'][0])
        # Read the continuous concrete bed of the two approaches back from the
        # exported quads. Each bed starts just inside the old deck edge.
        uv=raw['[[[mesh','u0'].reshape(-1,2)
        # Hidden damage pieces are translated down 9 units. Only the abutments
        # have actual rest coordinates deeper than 0.7 below the water.
        first=np.flatnonzero(p[:,1]<-.7)[0]
        fixed_ix=ix[first]
        bed=[]
        for face in tri:
            if face[0]<first-8 or face[1]!=face[0]+1 or face[2]!=face[0]+2:
                continue
            if not np.allclose(uv[face[0]],UV['Concrete']):continue
            quad=p[face[0]:face[0]+4]
            if np.ptp(quad[:,1])<.35:
                assert np.all(ix[face[0]:face[0]+4]==fixed_ix)
                bed.append(quad)
        assert bed
        assert np.all(ix[first:]==fixed_ix)
        for sequence in mats.values():
            assert np.allclose(sequence[:,fixed_ix-1,:3],0)
            assert np.allclose(sequence[:,fixed_ix-1,3:],[0,0,0,1])
        # Recover both deck edges from the actual export (deck underside is z=5.41).
        length=np.linalg.norm(end-start)
        direction=(end-start)/length
        local_x=(intact[:,[0,2]]@direction)*84/length
        keep=np.isclose(intact[:,1]+ramp(local_x)-clearance(local_x,length),
                        5.41*DECK_HEIGHT/BASE,atol=2e-5)
        # Each coarse web spans to its neighbour with no hole between segments.
        # There must be no static strip across a collapsed section.
        webtop=DECK_HEIGHT-ramp(local_x)+clearance(local_x,length)-.065
        web=np.isclose(intact[:,1],webtop,atol=1e-5) & np.all(np.isclose(uv,UV['Asphalt']),axis=1)
        spans=local_x[web].reshape(8,4)
        assert np.allclose(spans[:,[0,2]].ravel(),
                           [-42,-30,-30,-18,-18,-6,-6,0,0,6,6,18,18,30,30,42],atol=.001)
        assert np.min(intact[web,1])>.75
        for phase,broken in [(3,[]),(4,[3,4]),(5,[2,3,4,5])]:
            moved=transform(p[web],ix[web],mats[f'hp{phase}'][0])
            shift=np.linalg.norm(moved-intact[web],axis=1).reshape(8,4)
            assert np.flatnonzero(shift.max(axis=1)>.01).tolist()==broken
        deck=intact[keep][:,[0,2]]
        along=deck@direction
        normal=np.array([-direction[1],direction[0]])
        for side,sampling in enumerate([along.min(),along.max()]):
            edge=deck[np.isclose(along,sampling)]
            assert np.ptp(edge@normal)>.9*width,(rule,edge)
            assert abs(sampling)*2>np.linalg.norm(end-start)-.04
            mid=center+sampling*direction
            assert np.linalg.norm(mid-(start,end)[side])<.012,(rule,side,mid)
            # Cross sections must overlap the deck, connect all the way to
            # the bank, and finish underground even at the top of the rails.
            sections=[]
            for quad in bed:
                left,right=quad[:2],quad[[3,2]]
                if side==0:left,right=right,left
                if (quad[:,[0,2]].mean(0)@direction)*(2*side-1)<0:continue
                if sections:assert np.allclose(sections[-1],left),(rule,side)
                else:sections.append(left)
                sections.append(right)
            assert len(sections)>=17
            assert abs(sections[0][:,[0,2]].mean(0)@direction)<abs(sampling)
            assert abs(sections[0][0,1]+.008-LANDING_HEIGHT)<.001
            toe=sections[-1].copy()
            toe[:,[0,2]]+=center
            if (model,side) in (('kerch',1),('approach',0)):
                island_edges.append(toe)
            else:
                for x,h,z in np.linspace(*toe,33):
                    assert h+.06<ground(x,z),(rule,side,h,ground(x,z))
                grounded+=1
            for offset in np.linspace(-width/2,width/2,33):
                point=pixel(mid+normal*offset)
                assert colors[m.getpixel(point)]==banks[side],(rule,side,point)
                assert 95<=height.getpixel(point)<=95+10*LANDING_HEIGHT,(rule,side,point)
        # At level 4 the middle is open. At zero both adjoining spans fall too.
        above=[]
        for stage in [3,4,5]:
            pose=transform(p,ix,mats[f'hp{stage}'][0])
            above.append(int(np.count_nonzero(keep & np.isclose(pose[:,1],intact[:,1],atol=.001))))
        assert above[1]<above[0] and above[2]<above[1],(rule,above)
        print(hp,rule,model,'OK',len(p),len(tri))
    assert grounded==50 and len(island_edges)==2
    assert np.allclose(*island_edges,rtol=0,atol=.002),island_edges
    print('PASS: 50 buried ends and two matching sections on Tuzla')
    return entries


if __name__ == '__main__':
    assets()

