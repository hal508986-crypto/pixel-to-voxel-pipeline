"""各ラウンドの変更は原画の上書きとタイムシートに分けて記録。"""
from poses import pose,timeline,lead,back,rear,pull,fold,tuck
def second(p,c,name):
    p['cross'].update(body=[32,7,1,47,24,4,14,0],R=[93,96,0,-1,0],L=[-55,52,41,-6,0])
    p['carry'].update(R=[32,112,24,-16,0],L=rear)
    p['high'].update(body=[38,8,11,30,-39,20,35,-14],r=[137,141,-53,18,0,1],R=[-74,-35,44,21,0])
    p['front'].update(r=[97,89,-12,14,1,1],R=[-72,0,41,3,0])
    p['wheel'].update(body=[36,7,10,70,-29,32,55,0],r=[108,99,-27,23,0,1],L=[-74,-49,55,29,0],R=[13,110,32,23,0])
    p['sweep'].update(r=[96,52,-19,67,2,1],R=[48,106,32,24,0])
    p['arc'].update(r=[94,17,15,-71,12,1])
    p['dive'].update(l=[-31,-80,51,-14,15,1],r=[53,42,21,18,1,1],R=[-87,-54,29,10,0])
    p['heel'].update(body=[44,12,0,27,-25,13,19,27],l=[31,-91,58,-20,14,1],r=[49,39,21,16,2,1])
    p['impact']=pose(29,6,1,19,8,9,10,L=lead,R=back)
    p['finish']=pose(36,8,11,26,-31,16,34,L=lead,R=back,r=[114,112,-23,18,0,1],hit='r')
    p['airfoot'].update(r=[78,64,-15,19,0,1],l=[-23,-75,45,0,13,1])
    p['rise'].update(R=[114,148,12,-5,0])
    schedules={
        'Punch':'0/ready 5/load 7/cross 9/cross 12/carry 18/ready',
        'HighKick':'0/ready 4/squat 8/knee 11/high 14/high 17/cut 20/fold 27/ready',
        'RoundhouseKick':'0/ready 6/wind 10/arc 13/wheel 14/wheel 18/sweep 23/fold 30/ready',
        'Combo':'0/ready 3/open 5/jab 6/jab 9/load 11/cross 13/cross 17/knee 20/finish 23/finish 27/fold 34/ready',
        'DiveKick':'0/ready 5/squat 9/lift 15/apex 18/aim 21/dive 24/heel 26/impact 28/land 37/ready'}
    return p,timeline(schedules[name]) if name in schedules else c,'mixed','snap'

def third(p,c,name):
    p,c,_,_=second(p,c,name)
    p['cross'].update(body=[30,5,1,46,23,4,7,0],R=[94,97,-3,-4,0])
    p['load']['R']=[-39,83,43,-8,0]
    p['rise'].update(body=[34,2,0,43,-9,9,9,-18],R=[117,153,8,-6,0])
    p['float']['body'][0]=34
    p['high']['r']=[138,142,-57,14,0,1]
    p['wheel'].update(L=[-66,-47,62,36,0],R=[-37,4,58,35,0],r=[107,98,-21,20,0,1])
    p['fan']=pose(35,5,10,7,-17,29,26,L=[25,98,42,5,0],R=[-64,-24,57,29,0],r=[101,66,-20,-35,8,1])
    p['sweep'].update(body=[34,5,9,68,-13,19,46,0],r=[90,52,-14,49,4,1],L=[-52,-21,65,20,0])
    p['dive'].update(l=[-47,-88,62,8,13,1])
    p['heel'].update(l=[-21,-94,67,5,16,1])
    p['recoil']=pose(39,9,0,14,-2,6,13,L=lead,R=back,l=tuck,r=[78,-6,6,0,10,1])
    p['impact']['body'][0]=30
    p['turn']['body'][0]=73
    for k,v in p.items():
        for side in 'LR':
            a,b,d,e,r=v[side]
            if v['hit']==side or k in ('block','brace'):continue
            if a<0 and b>30:d=max(d,43);e=max(e,-6)
            if 0<=a<35:d=max(d,33);e=max(e,-8)
            if k in ('high','cut','heel','airfoot','finish','dive','sweep','wheel') and side=='L':
                d=max(45,d);e=max(-2,e)
            v[side]=[a,b,d,e,r]
    schedules={
        'Punch':'0/ready 5/load 7/cross 9/cross 12/carry 19/ready',
        'RoundhouseKick':'0/ready 6/wind 10/arc 12/fan 14/wheel 16/wheel 19/sweep 24/fold 31/ready',
        'DiveKick':'0/ready 5/squat 9/lift 15/apex 18/aim 21/dive 24/heel 26/recoil 28/impact 30/land 38/ready',
        'AerialCombo':'0/ready 5/squat 9/lift 12/airjab 13/airjab 16/switch 18/aircross 20/aircross 23/turn 26/airfoot 28/airfoot 31/down 35/land 43/ready'}
    return p,timeline(schedules[name]) if name in schedules else c,'focus' if name in ('Punch','Uppercut','PalmStrike','AerialCombo','Combo') else 'drive','accent'

def fourth(p,c,name):
    p,c,profile,_=third(p,c,name)
    for k,v in p.items():
        if k in ('ready','breath','carry','coil','fold','land','turn'):
            for side in ('L','R'):
                if v[side][0]<35:
                    v[side][2]+=6
                    v[side][3]+=3
    p['high']['r']=[137,141,-53,18,0,1]
    if name=='HighKick':profile='mixed'
    p['recoil']['body']=[39,9,0,19,-16,11,13,23]
    p['sweep']['R']=[60,107,47,2,0]
    p['aircross'].update(body=[76,6,1,48,23,-3,16,0],R=[87,89,-4,-1,0])
    p['lift']['r']=[12,-70,41,0,16,1]
    p['squat']['L']=[-58,2,47,23,0]
    p['squat']['R']=[-46,71,46,-3,0]
    p['upperhold']=pose(34,1,0,45,-9,11,13,L=back,R=[126,161,19,1,0],gaze=-18)
    if name=='Uppercut':c=timeline('0/ready 6/dip 8/scoop 10/rise 12/rise 15/upperhold 25/ready')
    return p,c,profile,'polish'
