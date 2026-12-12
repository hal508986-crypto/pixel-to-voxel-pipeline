"""原画から各版を再ベイクする。"""
from motion import *
from poses import P
from copy import deepcopy
import sys
SHEETS={
'Idle':'0ready 16breath 40ready',
'Walk':'0ready 6breath 12ready 18breath 24ready',
'Dash':'0run 8run2 16run',
'Guard':'0ready 5cover 12cover 15recoil 19cover 24cover 32ready',
'Thrust':'0ready 6coil 10point 12point 16pull 23ready',
'Lunge':'0ready 7sink 11stride 15line 18line 22brake 26back 32ready',
'Sweep':'0ready 8open 14arc 19wide 23turn 34ready',
'Heavy':'0ready 10high 15peak 19peak 25drop 29drop 32low 43ready',
'Combo':'0ready 4coil 7point 9point 15open 20arc 24wide 29stride 34line 37line 42back 49ready',
'JumpAttack':'0ready 6fold 10spring 15climb 21hang 24hang 29aim 33fall 36hit 40catch 43crush 53ready'}
HITS=('point','line','wide','drop','hit')
def sheet(s):
    import re
    return [(int(a),b) for a,b in re.findall(r'(\d+)([A-Za-z]+)',s)]
def recipe(tag,n):
    p=deepcopy(P)
    c=sheet(SHEETS[n])
    mode='A';curve='smooth'
    if tag!='R1':
        from revisions import revise
        p,c,mode,curve=revise(tag,n,p,c)
    return p,c,mode,curve
def segment(a,b,u,curve):
    v=u*u*(3-2*u)
    if curve in ('snap','flow') and b in HITS and a!=b:v=u**3*(4-3*u)
    if curve=='burst':
        if b in ('point','line','drop') and a!=b:v=u**4*(5-4*u)
        if b=='fall':v=u*u*(1.55-.55*u)
        if a=='fall':v=u*(.82+.18*u)
        if b=='climb':v=1-(1-u)**1.45
        if b=='spring':v=u*u
    if curve in ('flow','burst'):
        if b=='arc':v=u*u*(2-u)
        if a=='arc':v=u+u*u*(1-u)
    return v
def make(tag):
    size=tag if tag in LENGTHS else 'standard'
    d=spec(size);m=Model();equip(m,d)
    records={};defs={};events={};motion={};rules={}
    for n in list(SHEETS)[:-1]+['JumpStart','JumpAttack','Land']:
        parent='JumpAttack' if n in ('Land','JumpStart') else n
        p,c,mode,curve=recipe(tag,parent)
        if n in ('Land','JumpStart'):
            i=next(i for i,(_,k) in enumerate(c) if k==('hang' if n=='JumpStart' else 'hit'))
            c=c[:i+1] if n=='JumpStart' else [(f-c[i][0],k) for f,k in c[i:]]
        rate=96 if n in ('Idle','Walk','Dash') else 192
        if curve in ('flow','burst') and n in ('Thrust','Lunge','Combo','Sweep'):rate=384
        frames=np.arange(c[-1][0]*rate//24+1)*24/rate
        loc=m.world(n,frames/24) if n in ('Walk','Dash') else [None]*len(frames)
        samples=[];j=0
        for f,l in zip(frames,loc):
            if f>c[j+1][0]:j+=1
            f0,a=c[j];f1,b=c[j+1]
            v=segment(a,b,(f-f0)/(f1-f0),curve)
            pose={k:(1-v)*np.array(p[a][k])+v*np.array(p[b][k]) for k in p[a]}
            samples.append(solve(m,pose,d,mode,l,1 if tag=='R1' else int(tag[1]) if tag.startswith('R') else 5))
        peaks=[[f,k] for i,(f,k) in enumerate(c) if k in HITS and (i==0 or k!=c[i-1][1])]
        ex=dict(loop=n in ('Idle','Walk','Dash'),peaks=peaks,profile=mode)
        records[n]=bake(m,'Spear_'+n,samples,rate,ex)
        defs[n]=dict(timeline=c,poses={k:p[k] for f,k in c},curve=curve,profile=mode)
        events[n]=dict(events=c,impact=peaks,loop=ex['loop'])
        motion[n]=dict(hz=rate,root_vox=[k[0][0].tolist() for k in samples],external_mps={'Dash':1.5,'Walk':.6279}.get(n,0))
        rules[n]=dict(profile=mode,range_vox=PROFILES[mode],intervals=[[f,t] for (f,a),(t,b) in zip(c,c[1:]) if a not in ('ready','breath') or b not in ('ready','breath')])
    m.save('models/'+tag+'.glb')
    for suffix,x in [('',records),('_poses',defs),('_events',events),('_root',motion),('_contract',rules)]:dump('data/'+tag+suffix+'.json',x)
    dump('profiles.json',PROFILES)
    print(tag,flush=True)
if __name__=='__main__':
    for tag in sys.argv[1:]:make(tag)
