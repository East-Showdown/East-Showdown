"""Rebuild map bridges from the compact V3 scene export. Run with Python, NumPy and Pillow."""
import gzip
import json
import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image
from landings import roadbed

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEST = ROOT / 'gfx/models/buildings/es_bridges'
DATA = json.loads(gzip.decompress((HERE / 'models.json.gz').read_bytes()))
DATA['approach'] = [p for p in DATA['kerch'] if not p['name'].startswith('Arch')]
# Low eastern twin viaduct: two extra bents support the unarched centre.
for part in DATA['kerch']:
    if part['name'] in ('Pier -30 | 1-0', 'Pier 30 | 1-0'):
        DATA['approach'].append(dict(part, vertices=[[x-math.copysign(24,x), y,z]
                                                      for x,y,z in part['vertices']]))
BASE = 6.15
FRAMES = [1, 15, 30, 45, *range(60, 145, 2)]
CLIPS = {f'hp{i}': [f,f] for i,f in enumerate((1,15,30,45,98,144))}
CLIPS.update(drop=list(range(60,99,2)), collapse=list(range(98,145,2)),
             destroy=list(range(60,145,2)))
# HP index, crossing rule, type, two surveyed road ends (X/Z), width, stable mesh number.
# Strait marker endpoints do not always line up with the approach roads.
# Keep the original IDs on migration. Dnipro South used to share Paton's mesh.
SITES = [
    ( 1, 'KYIV_NORTH',          'cable',    (1837.28, 1500.45), (1843.82, 1501.31), 0.89, 1),
    ( 2, 'KYIV_PRENORTH',       'rail',     (1840.69, 1495.13), (1845.57, 1496.95), 0.66, 2),
    ( 3, 'KYIV_PODOLSK',        'girder',   (1839.34, 1490.51), (1843.95, 1491.04), 0.72, 3),
    ( 4, 'KYIV_METRO',          'girder',   (1843.36, 1486.50), (1848.61, 1488.29), 0.80, 4),
    ( 5, 'KYIV_PATON',          'girder',   (1845.23, 1482.08), (1851.74, 1484.01), 0.85, 5),
    ( 6, 'KYIV_DARNITSKIY',     'rail',     (1846.59, 1479.56), (1852.56, 1480.66), 0.74, 6),
    ( 7, 'KYIV_SOUTH',          'cable',    (1847.29, 1475.67), (1852.60, 1476.01), 0.85, 7),
    ( 9, 'CHERKASI',            'rail',     (2059.93, 1264.87), (2070.18, 1284.34), 1.00, 8),
    (11, 'KREMENCHUG',          'rail',     (2266.58, 1169.48), (2265.21, 1175.02), 0.68, 9),
    (13, 'KAMENSKOE',           'girder',   (2437.43, 1054.89), (2436.47, 1060.66), 0.80, 10),
    (14, 'DNIPRO_KAYDAK',       'girder',   (2490.20, 1046.78), (2493.46, 1052.28), 0.83, 11),
    (15, 'DNIPRO_AMUR',         'rail',     (2498.53, 1044.46), (2500.83, 1049.28), 0.69, 12),
    (16, 'DNIPRO_CENTRAL',      'girder',   (2503.30, 1041.85), (2505.32, 1048.31), 0.85, 13),
    (17, 'DNIPRO_MEREFO',       'rail',     (2506.51, 1040.16), (2508.88, 1045.36), 0.68, 14),
    (18, 'DNIPRO_SOUTH',        'girder',   (2507.20, 1029.49), (2513.81, 1031.11), 0.85, 22),
    (20, 'ZAPOROZHYE_FIRST',    'girder',   (2507.49, 904.26), (2512.37, 905.42), 0.78, 15),
    (20, 'ZAPOROZHYE_SECOND',   'girder',   (2503.21, 910.28), (2505.51, 907.26), 0.68, 16),
    (20, 'ZAPOROZHYE_THIRD',    'rail',     (2504.47, 900.48), (2510.32, 900.51), 0.71, 17),
    (22, 'SADOVOE',             'rail',     (2171.96, 656.50), (2174.08, 652.12), 0.62, 18),
    (23, 'ANTONOVKA',           'girder',   (2161.88, 650.14), (2162.44, 655.71), 0.82, 19),
    (24, 'CHONGAR_FIRST',       'girder',   (2406.31, 512.86), (2412.39, 516.26), 0.66, 23),
    (25, 'CHONGAR_SECOND',      'rail',     (2417.98, 496.78), (2420.26, 503.29), 0.68, 24),
    (26, 'CHONGAR_THIRD',       'girder',   (2432.74, 506.47), (2429.98, 510.35), 0.82, 25),
    (27, 'GENICHESK',           'girder',   (2465.96, 547.16), (2468.32, 541.68), 0.75, 26),
    (28, 'CRIMEA',              'kerch',    (2712.44, 366.74), (2721.93, 359.87), 1.64, 20),
    (28, 'CRIMEA',              'approach', (2726.85, 355.17), (2732.90, 344.69), 1.64, 21),
]

DECK_HEIGHT = .895
LANDING_HEIGHT = .855
MESH_IDS = {(rule, model): number for _,rule,model,_,_,_,number in SITES}


def placements():
    rows = [line.split(';') for line in (ROOT/'map/adjacencies.csv').read_text(encoding='utf-8-sig').splitlines()]
    for hp, rule, model, start, end, width, _ in SITES:
        row = next(r for r in rows if len(r)>8 and r[8]==rule+'_STRAIT'
                   and (rule!='CRIMEA' or (model=='kerch')==(r[0]=='16806')))
        prefix=1811 if rule=='ZAPOROZHYE_SECOND' or model=='approach' else 1812 if rule=='ZAPOROZHYE_THIRD' else 1810
        yield hp,rule,model,np.array(start),np.array(end),width,tuple(map(int,row[:2])),int(f'{prefix}{hp}')


def ramp(longitudinal):
    # The outer 12 units are the two fixed end spans. The central hinges stay level.
    return (DECK_HEIGHT-LANDING_HEIGHT)*np.clip((np.abs(longitudinal)-30)/12,0,1)


def clearance(x, length):
    # Keep the landing joints at their surveyed heights. A longer over-water
    # run can accommodate more rise without an abrupt slope at its approaches.
    rise = np.clip(.055*(length-3), .10, .54)
    return rise*np.clip((42-np.abs(x))/24, 0, 1)


def deck_web(linear, length, width, tracks):
    """Low-detail, closed underdeck. Split at the same hinges as the road."""
    verts, coords, joints, faces = [], [], [], []
    edges = (-42, -30, -18, -6, 0, 6, 18, 30, 42)
    for section,(a,b) in enumerate(zip(edges,edges[1:])):
        motion = str(section) if 2 <= section <= 5 else ''
        joint = next(i for i,(tag,seq) in enumerate(tracks,1) if tag==motion and all(seq))
        corners = []
        for x in (a,b):
            centre = linear[:,0]*x
            top = DECK_HEIGHT-ramp(x)+clearance(x,length)-.065
            for zw,h in ((-.495,top),(.495,top),(.465,top-.16),(-.465,top-.16)):
                corners.append(centre+linear[:,1]/np.linalg.norm(linear[:,1])*width*zw+[0,h,0])
        for inds in ((0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7),(3,2,1,0),(4,5,6,7)):
            off=len(verts)
            verts.extend(corners[j] for j in inds)
            coords.extend([UV['Asphalt' if inds[0]==0 else 'Concrete']]*4)
            joints.extend([[joint,-1,-1,-1]]*4)
            faces.extend([(off,off+1,off+2),(off,off+2,off+3)])
    return np.array(verts),coords,joints,np.array(faces)


def prop(key,kind,values):
    header = b'!'+bytes([len(key)])+key.encode()+kind.encode()
    if kind=='s':
        return header + struct.pack('<II',1,len(values)+1) + values.encode()+b'\0'
    vec = np.asarray(values,dtype='<'+kind).ravel()
    assert np.isfinite(vec).all()
    return header + struct.pack('<I',len(vec))+vec.tobytes()


HEADER = b'@@b@'+prop('pdxasset','i',[1,0])
PALETTE = {m[0]:m[1:] for parts in DATA.values() for part in parts for m in part['materials']}
# Repaint only the two original enamel slots of the rail trusses (linear RGB).
PALETTE.update({'Red oxide': (.45, .50, .54), 'Faded vermilion': (.70, .74, .76)})
UV = {m:((i%8+.5)/8,(i//8+.5)/4) for i,m in enumerate(PALETTE)}


def textures():
    assert len(PALETTE)<=32
    diffuse = np.zeros((128,256,4),np.uint8)
    spec = diffuse.copy()
    for i,(name,color) in enumerate(PALETTE.items()):
        tile = np.s_[32*(i//8):32*(i//8+1),32*(i%8):32*(i%8+1)]
        rgb = np.clip((1.055*np.power(color,1/2.4)-.055)*255,0,255).astype(int)
        diffuse[tile] = (*rgb,255)
        spec[tile] = (0,110,0,90) if name in ('Zinc','Railheads','Cables') else (0,66,0,38)
    Image.fromarray(diffuse).save(DEST/'es_bridge_diffuse.dds')
    Image.fromarray(spec).save(DEST/'es_bridge_specular.dds')
    Image.new('RGBA',(16,16),(128,128,255,128)).save(DEST/'es_bridge_normal.dds')


def shape(model):
    # Index shared vertices by material. Keep separate top and side normals on flat slabs.
    verts,uv,bones,tri = [],[],[],[]
    tracks = {}
    for part in DATA[model]:
        tag=part['name'].split(' | ')[0]
        motion=tag if tag in ('2','3','4','5') or tag.startswith('Arch') else ''
        frames=np.array(part['frames'])
        key=(motion,tuple(frames[:,0]))
        if key not in tracks:
            tracks[key]=frames
        ix=list(tracks).index(key)+1
        points=np.array(part['vertices'])+frames[0,1:4]
        seen={}
        for mi,*face in part['faces']:
            a,b,c=points[face[:3]]
            normal=np.cross(b-a,c-a)
            area=np.linalg.norm(normal)
            if area<1e-8:continue
            axis=int(np.argmax(abs(normal)))
            # Omit small downward faces and hidden detail under the deck.
            if normal[2]<-.99*area and not motion:continue
            if area<.009:continue
            flat=(axis+1)*int(np.sign(normal[axis])) if area>.48 else 0
            ids=[]
            for idx in face:
                lookup=(idx,mi,flat)
                if lookup not in seen:
                    seen[lookup]=len(verts)
                    verts.append(points[idx])
                    uv.append(UV[part['materials'][mi][0]])
                    bones.append([ix,-1,-1,-1])
                ids.append(seen[lookup])
            # Blender Z-up to game Y-up reverses winding.
            tri.extend((ids[0],ids[j+1],ids[j]) for j in range(1,len(ids)-1))
    assert len(verts)<65536 and len(tracks)<63
    return np.array(verts),uv,bones,np.array(tri),tracks


def quat(euler):
    x,y,z=euler*.5
    a,b,c=math.cos(x),math.cos(y),math.cos(z)
    u,v,w=math.sin(x),math.sin(y),math.sin(z)
    return np.array([u*b*c-a*v*w,a*v*c+u*b*w,a*b*w-u*v*c]),a*b*c+u*v*w


def build_mesh(name,model,linear,orient,shape_data,landings):
    points,uv,bones,tri,tracks=shape_data
    pos=points@linear.T
    pos[:,1]-=ramp(points[:,0])
    length=84*np.linalg.norm(linear[:,0])
    # Extend the pier shafts rather than pulling their foundations off the bed.
    pos[:,1]+=clearance(points[:,0],length)*np.clip((points[:,2]-1)/3,0,1)
    width=landings[1][landings[0]][3]
    web,web_uv,web_bones,web_tri=deck_web(linear,length,width,tracks)
    tri=np.vstack([tri,web_tri+len(pos)])
    pos=np.vstack([pos,web])
    uv=uv+web_uv
    bones=bones+web_bones
    # Static approach geometry shares the first fixed support's joint. Never
    # attach an approach to a span that can disappear during a collapse.
    fixed=next(i for i,(motion,visible) in enumerate(tracks,1) if not motion and all(visible))
    extension,extra_uv,extra_bones,extra_tri=roadbed(*landings,LANDING_HEIGHT,UV,fixed)
    tri=np.vstack([tri,extra_tri+len(pos)])
    pos=np.vstack([pos,extension])
    assert len(pos)<65536
    uv=uv+extra_uv
    bones=bones+extra_bones
    a,b,c=pos[tri].transpose(1,0,2)
    fn=np.cross(b-a,c-a)
    fn/=np.maximum(np.linalg.norm(fn,axis=1,keepdims=True),1e-12)
    normals=np.zeros_like(pos)
    for col in tri.T:np.add.at(normals,col,fn)
    normals[np.linalg.norm(normals,axis=1)<1e-6]=[0,1,0]
    normals/=np.linalg.norm(normals,axis=1,keepdims=True)
    axes=np.eye(3)[np.argmin(abs(normals),axis=1)]
    ta=np.cross(normals,axes)
    ta/=np.linalg.norm(ta,axis=1,keepdims=True)
    ta=np.column_stack([ta,np.ones(len(ta))])
    low,high=pos.min(0),pos.max(0)
    mesh=HEADER+b'[object\0[[es_bridgeShape\0[[[mesh\0'
    for k,v in [('p',pos),('n',normals),('ta',ta),('u0',uv),('tri',tri),
                ('boundingsphere',[*(.5*(low+high)),np.linalg.norm(high-low)/2])]:
        mesh+=prop(k,'i' if k=='tri' else 'f',v)
    mesh+=b'[[[[aabb\0'+prop('min','f',low)+prop('max','f',high)
    mesh+=b'[[[[material\0'+prop('shader','s','PdxMeshAdvanced')
    for k,t in [('diff','diffuse'),('n','normal'),('spec','specular')]:
        mesh+=prop(k,'s','es_bridge_'+t+'.dds')
    mesh+=b'[[[[skin\0'+prop('bones','i',[1])+prop('ix','i',bones)+prop('w','f',[[1,0,0,0]]*len(pos))
    mesh+=b'[[[skeleton\0'
    names=['root']+[f's{i}' for i in range(len(tracks))]
    for j,node in enumerate(names):
        mesh+=b'[[[['+node.encode()+b'\0'+prop('ix','i',[j])
        if j:mesh+=prop('pa','i',[0])
        mesh+=prop('tx','f',[1,0,0,0,1,0,0,0,1,0,0,0])
    mesh+=b'[locator\0'
    for node,x in [('center',0),('west',-10.8),('east',11.5)]:
        p=linear@[x,0,.64]
        mesh+=b'[['+node.encode()+b'\0'+prop('p','f',p)+prop('q','f',[0,0,0,1])
        mesh+=prop('tx','f',[1,0,0,0,0,1,0,0,0,0,1,0,*p,1])+prop('pa','s','root')
    (DEST/(name+'.mesh')).write_bytes(mesh)
    print(name,model,len(pos),len(tri),len(names))
    # Write rigid transforms in map space; the joint rest matrices are identity.
    samples={}
    for fi,f in enumerate(FRAMES):
        pose=[([0,0,0],[0,0,0,1])]
        for (motion,_),frames in tracks.items():
            visible=frames[fi,0]
            q=np.array([0.,0.,0.,1.])
            trans=np.zeros(3)
            if not visible:
                trans[1]=-9
            elif motion:
                pivot=linear@frames[0,1:4]
                pivot[1]+=clearance(frames[0,1],length)
                delta=linear@(frames[fi,1:4]-frames[0,1:4])
                axis,q[3]=quat(frames[fi,4:])
                q[:3]=-orient@axis
                v=q[:3]
                trans=delta-2*np.cross(v,np.cross(v,pivot)+q[3]*pivot)
                # Short crossings need extra vertical travel to reach the water.
                if motion in ('2','3','4','5'):
                    reach=6 if motion in ('3','4') else 12
                    fall=abs(math.sin(frames[fi,5]))
                    trans[1]-=max(0,.99+clearance(0,length)-reach*np.linalg.norm(linear[:,0]))*fall**2
            pose.append((trans,q))
        samples[f]=pose
    for clip,seq in CLIPS.items():
        anim=HEADER+b'[info\0'+prop('fps','f',[12])+prop('sa','i',[len(seq)])+prop('j','i',[len(names)])
        for j,node in enumerate(names):
            t,q=samples[seq[0]][j]
            anim+=b'[['+node.encode()+b'\0'+prop('sa','s','tq' if j else '')+prop('t','f',t)+prop('q','f',q)+prop('s','f',[1])
        anim+=b'[samples\0'
        for ix,key in enumerate('tq'):
            anim+=prop(key,'f',[p[ix] for f in seq for p in samples[f][1:]])
        (DEST/f'{name}_{clip}.anim').write_bytes(anim)

def write(path, text):
    path.write_text(text.rstrip()+'\n', encoding='utf8', newline='\n')


def states():
    result = []
    for number,clip in enumerate(CLIPS):
        if number<6:
            result.append(f'\tstate = {{ name = "hp{number}" animation = "{clip}" looping = yes animation_blend_time = 0 }}')
            continue
        target=4 if clip=='drop' else 5
        lines=[f'\tstate = {{ name = "hp{number}" animation = "{clip}" looping = no next_state = "hp{target}" animation_blend_time = 0']
        lines.append('\t\tevent = { time = 0.05 sound = { soundeffect = "explosion_cement" } }')
        if clip!='collapse':
            lines.append('\t\tevent = { time = 0.68 node = "center" particle = "water_impact_small_particle" trigger_once = yes }')
        if clip!='drop':
            for node,t in [('west',.77),('east',.98)]:
                t += 38/24 if clip=='destroy' else 0
                lines.append(f'\t\tevent = {{ time = {t:.2f} node = "{node}" particle = "water_impact_small_particle" trigger_once = yes }}')
        result.append('\n'.join(lines+['\t}']))
    return '\n'.join(result)


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    textures()
    shapes={k:shape(k) for k in DATA}
    terrain=np.asarray(Image.open(ROOT/'map/heightmap.bmp'))[::-1]
    sites={MESH_IDS[key,model]:(model,a,b,w) for _,key,model,a,b,w,_,_ in placements()}
    gfx=['objectTypes = {']
    anim=[]
    entities=[]
    spawn=['# Generated by tools/bridge_models/build.py. Alignment is baked into the model.',
           'esb_place_crossings = {']
    models={}
    for hp,rule,model,a,b,width,banks,entity_id in placements():
        vector=b-a
        length=np.linalg.norm(vector)
        ident=MESH_IDS[rule,model]
        if ident not in models:
            name=f'esb_{model}_{ident:02}'
            models[ident]=name
            x,z=vector/length
            orient=np.array([[x,-z,0],[0,0,1],[z,x,0]])
            scale=[length/84,width/dict(girder=7.8,cable=7.8,rail=5.6,kerch=12.8,approach=12.8)[model],DECK_HEIGHT/BASE]
            build_mesh(name,model,orient@np.diag(scale),orient,shapes[model],(ident,sites,terrain))
            gfx.extend(['\tpdxmesh = {',f'\t\tname = "{name}_mesh"',f'\t\tfile = "gfx/models/buildings/es_bridges/{name}.mesh"'])
            for clip in CLIPS:
                aid=f'{name}_{clip}'
                anim.append(f'animation = {{ name = "{aid}" file = "{aid}.anim" }}')
                gfx.append(f'\t\tanimation = {{ id = "{clip}" type = "{aid}" }}')
            gfx.append('''\t\tmeshsettings = {
            name = "es_bridgeShape"
            index = 0
            texture_diffuse = "es_bridge_diffuse.dds"
            texture_normal = "es_bridge_normal.dds"
            texture_specular = "es_bridge_specular.dds"
            shader = "PdxMeshAdvanced"
        }
    }'''.replace('    ','\t'))
            entities.append('entity = {')
            if len(models)>1:
                entities.append('\tclone = "esb_cable_01_entity"')
            entities.extend([f'\tname = "{name}_entity"', f'\tpdxmesh = "{name}_mesh"'])
            if len(models)==1:
                entities.extend(['\tscale = 1','\tdefault_state = "hp0"',states()])
            entities.append('}')
        x,z=(a+b)*.5
        spawn.extend([f'\t# {rule} ({banks[0]} - {banks[1]}), HP slot {hp}',
                      f'\tcreate_entity = {{ entity = {models[ident]}_entity id = {entity_id} x = {x:.3f} y = {z:.3f} z = 0 rotation = 0 scale = 1 min_zoom = 4000 }}'])
    write(ROOT/'gfx/entities/es_bridges.gfx','\n'.join(gfx+['}']))
    write(ROOT/'gfx/entities/es_bridges.asset','\n'.join(entities))
    write(DEST/'es_bridges.asset','\n'.join(anim))
    write(ROOT/'common/scripted_effects/ES_bridge_placements.txt','\n'.join(spawn+['}']))
    events=['# Generated by tools/bridge_models/build.py. Each timer retains its own HP index.',
            'add_namespace = esb_finish']
    for i in sorted({site[0] for site in SITES}):
        events.append(f'''
country_event = {{
    id = esb_finish.{i}
    hidden = yes
    is_triggered_only = yes
    immediate = {{
        set_temp_variable = {{ esb_i = {i} }}
        esb_finish_animation = yes
    }}
}}'''.replace('    ','\t'))
    write(ROOT/'events/ES_bridge_finish.txt','\n'.join(events))


if __name__=='__main__':
    main()

