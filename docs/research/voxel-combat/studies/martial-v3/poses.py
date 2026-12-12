"""演技原画。距離は vox、角度は度、左右は演者基準。"""
from copy import deepcopy
from rig import dump

# 腕は上腕仰角・前腕仰角・上腕外開き・前腕外開き・手の追加仰角
lead=[44,132,18,-18,0]
rear=[6,142,22,-12,0]
pull=[-42,85,26,-22,0]
back=[-65,-14,38,15,0]
straight=[88,94,7,-4,0]
# 脚は大腿仰角・下腿仰角・足の回転・横向き・外開き・自由脚率
fold=[89,-23,26,0,19,1]
tuck=[65,-54,45,0,17,1]
trail=[-12,-69,55,0,14,1]
ground=[30,-30,0,0,9,0]
def pose(y=33,z=0,x=0,yaw=-24,lean=9,bank=0,hip=-10,L=lead,R=rear,l=ground,r=ground,hit='',gaze=0):
    return dict(body=[y,z,x,yaw,lean,bank,hip,gaze],L=L,R=R,l=l,r=r,hit=hit)
P={
'ready':pose(),
'breath':pose(32.2,-.7,yaw=-27,lean=11,L=[41,129,19,-17,0]),
'load':pose(30,-5,yaw=-46,lean=14,hip=-19,L=[58,121,24,-20,0],R=pull),
'cross':pose(32,6,yaw=36,lean=18,hip=8,L=pull,R=straight,hit='R'),
'carry':pose(31,5,yaw=44,lean=19,hip=12,L=pull,R=[73,106,12,-6,0]),
'jab':pose(33,4,yaw=-43,lean=12,hip=-14,L=straight,R=pull,hit='L'),
'open':pose(28,-4,yaw=24,lean=2,hip=9,L=[-48,55,35,-18,0],R=[63,124,26,-13,0]),
'palm':pose(30,7,yaw=-46,lean=22,hip=-18,L=[82,92,6,0,66],R=back,hit='L'),
'push':pose(30,6,yaw=-51,lean=20,hip=-17,L=[75,91,12,0,54],R=back),
'dip':pose(26,-3,-3,-40,27,-12,-16,L=lead,R=[-31,56,27,0,0]),
'scoop':pose(31,5,0,15,15,-5,4,L=pull,R=[35,100,16,0,0]),
'rise':pose(35,3,1,41,-6,10,15,L=back,R=[103,155,15,2,0],hit='R',gaze=-16),
'float':pose(36,1,0,46,-10,10,22,L=back,R=[120,162,23,3,0],gaze=-18),
'coil':pose(34,3,7,-28,-4,6,-10,L=rear,R=lead,r=fold),
'front':pose(36,6,9,9,-20,9,15,L=lead,R=back,r=[92,80,-24,0,5,1],hit='r'),
'fold':pose(35,5,9,8,-10,9,14,L=lead,R=pull,r=[89,8,5,0,13,1]),
'knee':pose(35,5,8,-18,-10,13,12,L=rear,R=lead,r=[110,6,10,0,24,1]),
'high':pose(37,7,10,22,-31,24,27,L=[28,128,23,-10,0],R=back,r=[128,122,-42,0,7,1],hit='r',gaze=-10),
'cut':pose(36,6,9,26,-26,18,25,L=lead,R=back,r=[109,95,-34,0,10,1]),
'wind':pose(29,-4,3,-65,14,6,-31,L=[68,105,20,0,0],R=back),
'arc':pose(34,4,9,-30,-6,22,0,L=lead,R=pull,r=[92,20,10,-62,12,1]),
'wheel':pose(35,6,10,52,-23,28,48,L=back,R=[3,118,20,8,0],r=[103,99,-48,-6,2,1],hit='r'),
'sweep':pose(33,4,7,80,-10,21,64,L=back,R=lead,r=[88,57,-20,44,6,1]),
'land':pose(27,3,3,19,24,8,9,L=pull,R=lead),
'squat':pose(26,-4,0,-28,24,3,-15,L=back,R=pull),
'lift':pose(49,-2,0,-39,6,4,-9,L=lead,R=pull,l=fold,r=trail),
'airjab':pose(65,0,0,-46,17,7,-18,L=straight,R=pull,l=tuck,r=trail,hit='L'),
'switch':pose(74,2,0,-5,12,0,0,L=lead,R=rear,l=tuck,r=tuck),
'aircross':pose(76,4,0,41,16,-6,13,L=back,R=[82,83,8,0,0],l=trail,r=fold,hit='R'),
'turn':pose(71,4,0,3,-13,18,4,L=lead,R=back,l=trail,r=fold),
'airfoot':pose(58,8,0,34,-28,17,26,L=lead,R=back,l=trail,r=[81,66,-35,0,7,1],hit='r'),
'down':pose(43,5,0,9,1,6,6,L=rear,R=pull,l=[10,-24,18,0,9,1],r=tuck),
'apex':pose(83,-5,0,-42,17,8,-14,L=[93,146,30,0,0],R=back,l=tuck,r=fold,gaze=24),
'aim':pose(79,-2,0,-11,6,13,4,L=lead,R=back,l=trail,r=[95,-4,3,0,14,1],gaze=28),
'dive':pose(58,5,0,15,-22,18,18,L=[45,139,23,4,0],R=back,l=trail,r=[51,43,16,0,4,1],hit='r',gaze=26),
'heel':pose(38,10,0,22,-26,13,22,L=lead,R=back,l=tuck,r=[47,40,20,0,3,1],hit='r',gaze=23),
'block':pose(29,-2,0,-9,17,0,-7,L=[57,153,9,-26,0],R=[51,156,12,-24,0]),
'brace':pose(27,-5,0,-12,19,0,-11,L=[54,145,11,-23,0],R=[48,149,11,-26,0]),
'runA':pose(yaw=-28,lean=23,L=[55,131,17,-9,0],R=back),
'runB':pose(yaw=28,lean=23,R=[55,131,17,-9,0],L=back)
}
def timeline(s):
    return [[int(x.split('/')[0]),x.split('/')[1]] for x in s.split()]
C={k:timeline(s) for k,s in {
'Idle':'0/ready 17/breath 40/ready',
'Dash':'0/runA 8/runB 16/runA',
'Punch':'0/ready 5/load 8/cross 10/cross 13/carry 21/ready',
'PalmStrike':'0/ready 7/open 11/palm 14/palm 17/push 27/ready',
'Uppercut':'0/ready 6/dip 8/scoop 11/rise 13/rise 16/float 25/ready',
'FrontKick':'0/ready 6/coil 9/front 11/front 15/fold 22/ready',
'HighKick':'0/ready 4/squat 9/knee 12/high 15/high 18/cut 21/fold 29/ready',
'RoundhouseKick':'0/ready 6/wind 10/arc 14/wheel 16/wheel 20/sweep 24/fold 32/ready',
'Combo':'0/ready 3/open 6/jab 8/jab 11/load 14/cross 16/cross 21/coil 25/front 28/front 32/fold 39/ready',
'AerialCombo':'0/ready 5/squat 9/lift 12/airjab 14/airjab 16/switch 19/aircross 21/aircross 24/turn 27/airfoot 29/airfoot 32/down 36/land 44/ready',
'DiveKick':'0/ready 6/squat 10/lift 16/apex 19/aim 23/dive 26/heel 28/land 38/ready',
'Guard':'0/ready 4/block 12/block 14/brace 18/block 24/block 31/ready'
}.items()}
