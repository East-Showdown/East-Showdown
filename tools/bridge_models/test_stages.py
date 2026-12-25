"""Minimal interpreter for the script subset used by the bridge visuals; no HOI4 launch."""
from collections import defaultdict

from verify import parse, pdx, placements


def props(nodes):
    return {n.key:n.value for n in nodes}


def test():
    table=props(parse('common/scripted_effects/ES_bridges_scripted_effects.txt'))['init_dnipro_objects_array']
    arrays=defaultdict(list)
    for n in pdx.get_all(table,'add_to_array'):
        for key,value in props(n.value).items():
            if isinstance(value,str) and value.isnumeric():
                arrays[key].append(int(value))
    maxhp=arrays['global.dnipro_obj_max_hp']
    hp=arrays['global.dnipro_obj_current_hp']
    threshold=props(parse('common/scripted_effects/ES_bridges_constants_scripted_effects.txt'))['init_bridges_data']
    limit=float(pdx.val(pdx.get(threshold,'set_variable').value,'global.REPAIR_REQUIRED_HP_PERCENT'))
    arrays['global.dnipro_obj_critical_hp']=[m*limit for m in maxhp]
    assert len(maxhp)==len(hp)==29 and limit==.25
    script=props(parse('common/scripted_effects/ES_bridge_visuals.txt'))
    script.update(props(parse('common/scripted_effects/ES_bridge_placements.txt')))
    entries=pdx.get_all(parse('events/ES_bridge_finish.txt'),'country_event')
    events={pdx.val(n.value,'id'):pdx.get(n.value,'immediate').value for n in entries}
    expected=defaultdict(set)
    for index,*_,eid in placements():
        expected[index].add(eid)
    assert set(expected)=={i for i,v in enumerate(arrays['global.dnipro_obj_is_dam']) if v==0}
    assert len(expected)==len(events)==23
    values={}
    flags=set()
    ids=set()
    plays=[]
    timers=[]

    def get(key):
        if isinstance(key,list):
            op=props(key)
            return round(get(op['value'])*get(op['multiply']),3)
        if '^' in key:
            name,ix=key.split('^')
            return len(arrays[name]) if ix=='num' else arrays[name][int(get(ix))]
        return values[key] if key in values else float(key)

    def check(n):
        if n.key=='has_global_flag':return n.value in flags
        if n.key=='NOT':return not all(map(check,n.value))
        if n.key=='OR':return any(map(check,n.value))
        assert n.key=='check_variable',n
        a=n.value[0]
        x,y=get(a.key),get(a.value)
        return {'>':x>y,'<':x<y,'=':x==y}[a.op]

    def run(nodes,subst=None):
        last=False
        def expand(k):
            for tag,val in (subst or {}).items():
                k=k.replace('['+tag+']',val)
            return k
        for n in nodes:
            key,body=n.key,n.value
            if key in script:run(script[key])
            elif key=='limit':continue
            elif key in ('if','else_if','else'):
                if key!='if' and last:continue
                last=key=='else' or all(map(check,pdx.get(body,'limit').value))
                if last:run(body)
            elif key=='set_global_flag':flags.add(body)
            elif key=='clear_array':arrays[body].clear()
            elif key=='for_each_loop':
                args=props(body)
                for i,num in enumerate(arrays[args['array']]):
                    values[args['index']]=i
                    values[args['value']]=num
                    run([x for x in body if x.key not in ('array','index','value')])
            elif key=='create_entity':
                eid=int(pdx.val(body,'id'))
                assert eid not in ids
                ids.add(eid)
            elif key=='add_to_array':
                arrays[body[0].key].append(get(body[0].value))
            elif key=='set_temp_variable':
                values[body[0].key]=get(body[0].value)
            elif key=='set_variable':
                col,ix=body[0].key.split('^')
                assert col=='global.esb_last_stage'
                arrays[col][int(get(ix))]=get(body[0].value)
            elif key=='meta_effect':
                args=props(body)
                sub={k:str(int(get(v[2:-4]))) for k,v in args.items() if k!='text'}
                run(args['text'],sub)
            elif key=='set_entity_animation':
                eid=int(expand(pdx.val(body,'id')))
                assert eid in ids
                plays.append((eid,expand(pdx.val(body,'animation'))))
            elif key=='BOR':run(body,subst)
            elif key=='country_event':
                assert pdx.val(body,'hours')=='6'
                timers.append(events[expand(pdx.val(body,'id'))])
            else:raise AssertionError(n)

    def verify(index,pose):
        assert sorted(plays)==sorted((e,'hp'+str(pose)) for e in expected[index]),(index,pose,plays)
        plays.clear()

    for dead in (set(),{22,23},{24,25,26,27},set(expected)):
        flags.clear()
        if dead:
            flags.add('esb_bridges_v1')
        if 24 in dead:
            flags.add('esb_bridges_v2')
        ids.clear()
        hp[:]=[0 if i in dead else m for i,m in enumerate(maxhp)]
        run(script['esb_init'])
        assert 'esb_bridges_v3' in flags
        assert len(ids)==26 and not timers
        assert sorted(plays)==sorted((e,'hp5' if i in dead else 'hp0') for i in expected for e in expected[i])
        plays.clear()
        run(script['esb_sync_all'])
        assert not plays
    hp[:]=maxhp
    run(script['esb_sync_all'])
    plays.clear()
    for index in range(29):
        for pct,pose in [(100,None),(90,None),(89.99,1),(70,None),(69.99,2),(50,None),(49.99,3),
                         (25.01,None),(25,6),(1,None),(0,7),(0,None),(100,0),(0,8)]:
            hp[index]=round(maxhp[index]*pct/100,3)
            values['esb_i']=index
            run(script['esb_sync_slot'])
            if index in expected and pose is not None:verify(index,pose)
            assert not plays
            if timers:
                assert len(timers)==1 and pose in (6,7,8)
                run(timers.pop())
                verify(index,4 if pose==6 else 5)
        hp[index]=maxhp[index]
        run(script['esb_sync_slot'])
        plays.clear()
    for index in expected:
        hp[index]=0
    run(script['esb_sync_all'])
    assert len(timers)==len(expected)
    hp[:]=maxhp
    run(script['esb_sync_all'])
    plays.clear()
    for timer in timers:run(timer)
    assert not plays
    print('PASS: 29 slots, 26 entities, exact thresholds, direct hits, repair, late timers and migration')


if __name__=='__main__':
    test()

