"""Permanent bridge abutments, bank approaches and the low link over Tuzla."""
import numpy as np

# Run and sideways offset of the road beyond each deck end, in map units.
# Positive offset points to the left looking from the first bank to the second.
LANDINGS = {
    1: ((1.7, .35), (1.7, -.20)),
    2: ((1.6, .18), (1.6, -.48)),
    3: ((2.1, .47), (1.65, -.26)),
    4: ((2.05, .58), (1.65, -.24)),
    5: ((2.35, -.61), (1.6, -.39)),
    6: ((1.45, -.55), (1.85, .24)),
    7: ((1.7, -.28), (2.4, -.36)),
    8: ((2.45, .66), (1.65, .36)),
    9: ((1.85, .6), (1.6, .31)),
    10: ((2.0, .45), (1.9, -.23)),
    11: ((2.2, .42), (1.6, -.19)),
    12: ((1.75, -.09), (1.8, .64)),
    13: ((1.65, .48), (1.4, -.19)),
    14: ((2.45, .55), (1.65, .36)),
    15: ((1.04, .03), (1.7, -.35)),
    16: ((1.45, -.62), (1.26, -.16)),
    17: ((1.9, -.36), (2.35, -.96)),
    18: ((1.8, -.19), (3.1, -1.04)),
    19: ((2.95, .31), (1.4, -.52)),
    20: ((2.95, -1.36), None),
    21: (None, (2.95, 1.05)),
    22: ((2.05, .16), (1.65, -.65)),
    23: ((2.08, .05), (1.91, .16)),
    24: ((2.11, .22), (2.11, .28)),
    25: ((2.30, .57), (2.18, -.82)),
    26: ((1.65, -.34), (1.62, -.25)),
}


def unit(v):
    return v/np.linalg.norm(v)


def left(v):
    return np.array([-v[1], v[0]])


def ease(t):
    t = np.clip(t, 0, 1)
    return t*t*(3-2*t)


def roadbed(number, sites, heightmap, landing, uv, bone):
    """Construct the approaches in map units, after scaling the moving spans."""
    model, start, end, width = sites[number]
    origin = (start+end)*.5
    direction = unit(end-start)
    twin = model in ('kerch', 'approach')
    verts, coords, faces = [], [], []
    for side, spec in enumerate(LANDINGS[number]):
        sign = 2*side-1
        anchor = (start,end)[side]
        if spec is None:
            # Both meshes sample the same Hermite curve and meet halfway across
            # the island. Match the heading and gauge at both bridge ends.
            _, p0, p1, _ = sites[20]
            _, p2, p3, _ = sites[21]
            assert np.allclose(anchor, p1 if side else p2)
            distance = np.linalg.norm(p2-p1)
            v0, v1 = unit(p1-p0)*distance, unit(p3-p2)*distance

            def path(t):
                u = .5*t if side else 1-.5*t
                centre = p1+(p2-p1)*ease(u)+v0*u*(1-u)**2-v1*u*u*(1-u)
                tangent = (p2-p1)*6*u*(1-u)+v0*(1-u)*(1-3*u)+v1*u*(3*u-2)
                z = landing+(.54-landing)*ease(t)
                return centre, left(unit(tangent))*width*(1-.09*ease(t)), z
            count = 20
        else:
            run, bend = spec
            target = anchor+direction*sign*run+left(direction)*bend
            # Heightmap samples are tenths of a unit, with sea level at 95.
            ground = (float(heightmap[int(target[1]),int(target[0])])-95)*.1
            assert ground > 0, (number,side,target)

            def path(t):
                # Keep a continuous bearing at the joint, then curve toward the road.
                centre = anchor+direction*sign*run*t+left(direction)*bend*t*t
                tangent = direction*run+left(direction)*(2*sign*bend*t)
                taper = .28 if twin else .16
                span = left(unit(tangent))*width*(1-taper*ease(t))
                # Run the pavement, ballast and rails *through* the terrain.
                z = landing+(ground+.024-landing)*ease(t/.84)-.24*ease((t-.72)/.28)
                return centre, span, z
            count = 16

        def section(t):
            if t < 0:
                return anchor+direction*sign*t,left(direction)*width,landing
            return path(t)

        def pt(section,offset,dz):
            centre, normal, z = section
            x,y = centre-origin+normal*offset
            return (x,z+dz,y)

        def quad(mat, a,b,c,d):
            k = len(verts)
            verts.extend((a,b,c,d) if sign>0 else (d,c,b,a))
            coords.extend([uv[mat]]*4)
            faces.extend([(k,k+1,k+2),(k,k+2,k+3)])

        def strip(mat, lo, hi, dz=0):
            quad(mat,pt(prev,lo,dz),pt(prev,hi,dz),pt(cur,hi,dz),pt(cur,lo,dz))

        def raised(mat, lo, hi, dz, bottom):
            strip(mat,lo,hi,dz)
            for y in (lo,hi):
                corners = [pt(prev,y,dz),pt(prev,y,bottom),pt(cur,y,bottom),pt(cur,y,dz)]
                quad(mat,*(corners if y==hi else corners[::-1]))

        # A small overlap under the expansion joint closes the source deck's seam.
        prev = section(-.027)
        for i in range(count+1):
            cur = section(i/count)
            strip('Concrete',-.525,.525,-.008)
            # Full-depth sidewalls. The lower skirt stays buried even at low banks.
            for edge in (-1,1):
                def wall(s, bottom):
                    return pt(s,edge*(.60 if bottom else .525),-1.68 if bottom else -.008)
                corners = [wall(prev,False),wall(prev,True),wall(cur,True),wall(cur,False)]
                quad('Concrete' if i<=3 else 'Ash',*(corners if edge>0 else corners[::-1]))
                y = edge*.504
                raised('Pale precast concrete',y-.019,y+.019,.003,-.008)
            lanes = [(-2.98/12.8,6.4/12.8,False),(3.35/12.8,5.45/12.8,True)] if twin else [(0,1,model=='rail')]
            for mid,w,is_rail in lanes:
                if is_rail:
                    raised('Carbon',mid-w*.49,mid+w*.49,.006,-.008)
                    if i%2:
                        strip('Sleepers',mid-w*.34,mid+w*.34,.019)
                    for edge in (-1,1):
                        y = mid+edge*w*.195
                        raised('Railheads',y-w*.015,y+w*.015,.052,.006)
                else:
                    raised('Asphalt',mid-w*.484,mid+w*.484,0,-.008)
                    for edge in (-1,1):
                        y = mid+edge*w*.424
                        strip('Porcelain',y-w*.005,y+w*.005,.006)
                    if i%3==1:
                        strip('Porcelain',mid-w*.007,mid+w*.007,.006)
            if i==0:
                strip('Zinc',-.49,.49,.009)
                quad('Concrete',pt(prev,-.525,-1.68),pt(prev,.525,-1.68),
                     pt(prev,.525,-.008),pt(prev,-.525,-.008))
            prev = cur

    return np.array(verts),coords,[[bone,-1,-1,-1]]*len(verts),np.array(faces)
