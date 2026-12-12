"""原画・演技時間の版別差分。"""
from poses import pose
from build import sheet
def second(p,c,n):
    p['coil']=pose(29,-5,hip=-18,yaw=-65,bend=6,pitch=0,side=-20,rise=21,forward=3,slide=-12)
    p['sink']=pose(27,-5,hip=-15,yaw=-63,bend=11,pitch=0,side=-20,rise=19,forward=2,slide=-13)
    p['point']=pose(30,6,hip=-26,yaw=-74,bend=22,pitch=0,side=-19,rise=20,forward=29,slide=18,spacing=-4)
    p['line']=pose(24,13,2,-42,-80,34,2,4,pitch=0,side=-18,rise=19,forward=35,slide=23,spacing=-6,step=23)
    p['brake']['feet'][0]=23
    p['fold']=pose(25,-3,0,-15,-64,12,-3,4,-8,-4,-20,20,6,-6)
    p['recoil']=pose(28,-3,-1,-12,-17,14,0,2,62,22,-24,21,4,-5)
    p['open']=pose(29,-3,-3,-51,-137,11,-4,0,-98,10,-20,19,7,-8)
    p['turn']=pose(30,1,2,9,37,7,6,0,89,16,-22,20,11,3)
    p['hang']=pose(37,1,1,-30,-16,-5,-10,19,36,17,-22,24,10,0,alt=149,tuck=1)
    p['climb']=pose(39,0,0,-24,-50,-13,-6,-18,12,42,-22,24,7,-2,alt=98,tuck=.88)
    p['aim']['feet'][2]=143
    p['fall']['feet'][2]=102
    p['high']['prop'][0]=4
    p['peak']['prop'][0]=11
    stages={
      'Thrust':'0ready 6coil 9point 11point 14pull 20ready',
      'Lunge':'0ready 7sink 10stride 13line 16line 19brake 24back 30ready',
      'Sweep':'0ready 8open 12arc 15wide 17wide 21turn 32ready',
      'Combo':'0ready 4coil 7point 8point 12open 15arc 18wide 20wide 24stride 27line 30line 34back 41ready',
      'JumpAttack':'0ready 6fold 9spring 13climb 18hang 22hang 26aim 29fall 31hit 34catch 37crush 46ready'}
    return p,sheet(stages[n]) if n in stages else c
def third(p,c,n):
    p['brake']['prop'][2]=-21
    p['wide']['prop'][2]=-22
    p['wide']['body'][3:5]=[7,6]
    p['stride']['prop'][2:5]=[-22,20,13]
    p['line']['prop'][2]=-20
    p['run']['body'][4]=-59
    p['run2']['body'][4]=-63
    p['arc']['prop'][0]=-9
    p['hang']['body'][6]=-6
    p['hang']['prop'][0]=42
    p['aim']['prop'][0]=13
    p['fall']['prop'][0]=6
    p['toss']=pose(30,3,0,-12,-27,11,6,0,38,8,-22,20,15,6)
    if n=='Combo':
        c=sheet('0ready 4coil 7point 8point 12open 15arc 18wide 20wide 22toss 24stride 27line 30line 34back 41ready')
    return p,c
def fourth(p,c,n):
    for k,side in {'point':-21,'pull':-22,'open':-22,'arc':-22,'drop':-22,'low':-22,'crush':-22,'back':-21,'turn':-23,'line':-21,'toss':-23}.items():
        p[k]['prop'][2]=side
    p['line']['prop'][1]=3
    p['stride']['prop'][1]=-1
    p['line']['body'][5]=36
    p['point']['prop'][5]=20
    p['pull']['prop'][3:6]=[18,8,1]
    p['run']['prop'][2]=-20
    p['peak']['prop'][0]=18
    p['hit']['feet'][2]=36
    p['fall']['feet'][2]=103
    p['aim']['feet'][2]=144
    p['climb']['feet'][2]=110
    p['hang']['feet'][2]=156
    if n=='Heavy':c=sheet('0ready 9high 13peak 18peak 23drop 26drop 30low 39ready')
    return p,c
def revise(tag,n,p,c):
    p,c=second(p,c,n)
    if tag=='R2':return p,c,'B','snap'
    p,c=third(p,c,n)
    if tag=='R3':return p,c,'C','flow'
    p,c=fourth(p,c,n)
    if tag=='R4':return p,c,'D','burst'
    return selected(tag,n,p,c)

def selected(tag,n,p,c):
    mode='D';curve='burst'
    if n in ('Idle','Walk','Dash','Guard'):mode='A'
    if n=='Dash':
        p['run']['prop'][2]=-22
    if n in ('JumpAttack','Heavy'):
        p['aim']['prop'][0]=0
        p['fall']['prop'][0]=4
        p['hang']['prop'][0]=36
        p['spring']['prop'][2]=-23
    if n in ('Sweep','Combo'):
        p['arc']['prop'][2]=-24
        p['arc']['body'][4]=-75
        p['turn']['prop'][0]=83
    if n=='Combo':
        p['crossback']=pose(31,1,0,-40,-96,8,-2,0,-47,5,-25,23,14,4)
        c=sorted(c+[(10,'crossback')])
    if tag in ('fixed','fit_A'):
        mode='A'
        if n in ('Thrust','Lunge','Combo','Sweep','Heavy'):
            for k in ('point','line','brake','arc','open','turn','wide','peak','high','drop','low','pull','stride','crossback'):
                if k not in p:continue
                v=p[k]['prop']
                v[2]-=2
                v[6]=-81
                p[k]['body'][4]-=6
            p['line']['prop'][4]=26
            p['line']['body'][4]=-89
            p['arc']['body'][4]=-85
            p['point']['prop'][4]=24
            p['line']['prop'][7]=-7
    if tag.startswith('same_'):mode=tag[-1]
    if tag.startswith('fit_'):
        mode=tag[-1]
        if mode=='A':
            p['point']['body'][5]=26
            p['line']['body'][5]=36
            p['line']['prop'][5]=21
            p['point']['prop'][5]=22
        if mode=='B':
            p['line']['prop'][4]=38
            p['point']['prop'][4]=32
        if mode=='C':
            p['point']['prop'][4]=27
            p['point']['body'][4]=-78
            p['line']['prop'][4]=32
    if tag=='long':
        for k in ('drop','low','catch','crush','brake'):
            p[k]['prop'][1]*=.80
        p['hit']['feet'][2]=54
        p['fall']['feet'][2]=112
        p['peak']['prop'][1]=51
        p['high']['prop'][1]=46
    return p,c,mode,curve
