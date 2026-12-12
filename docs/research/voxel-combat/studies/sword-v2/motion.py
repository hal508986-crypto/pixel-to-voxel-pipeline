from rig import *
from math import radians,cos,sin
def Z(a):
    c,s=cos(radians(a)),sin(radians(a))
    return np.array([[c,-s,0],[s,c,0],[0,0,1.]])
def X(a):
    c,s=cos(radians(a)),sin(radians(a))
    return np.array([[1.,0,0],[0,c,-s],[0,s,c]])
def Y(a):
    c,s=cos(radians(a)),sin(radians(a))
    return np.array([[c,0,s],[0,1.,0],[-s,0,c]])
def length(x):return sqrt(x@x)
from math import sqrt
def unit(x):return x/max(1e-9,length(x))
def align(a,b):
    a,b=unit(a),unit(b)
    x,y,z=a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]
    k=np.array([[0.,-z,y],[z,0,-x],[-y,x,0]])
    return np.eye(3)+k+k@k/max(1e-8,1+a@b)
def chain(v,pole,a,b):
    u=unit(v);d=length(v)
    h=(a*a-b*b+d*d)/(2*d)
    return h*u+sqrt(max(0,a*a-h*h))*unit(pole-u*(u@pole))
def feet(m,T,W,p,floor,loc):
    step,lift,alt,tuck=p['feet']
    if loc is not None:
        T[1]=loc[1,:3,3];W[1]=loc[1,:3,:3];W[10:16]=loc[10:16,:3,:3]
        return
    for s,h in [(1,10),(-1,13)]:
        target=np.array([12*s,8.,10*s])
        if s>0:target+=[0,lift,step]
        hip=W[1]@T[h]
        if tuck:
            target+=tuck*(np.array([2,19,12]) if s>0 else np.array([-2,12,-8]))
        floor.append((s,h,target,hip))
        r=target-hip-T[1]
        T[1,1]=min(T[1,1],target[1]-hip[1]+sqrt(max(1,25.90**2-r[0]**2-r[2]**2)))
    for s,h,target,hip in floor:
        v=target-hip-T[1]
        knee=chain(v,np.array([s*.50,0,1]),sqrt(145),14)
        W[h]=align(T[h+1],knee)
        W[h+1]=align(T[h+2],v-knee)
        W[h+2]=Y(s*15)@X(tuck*(26 if s>0 else 52))
