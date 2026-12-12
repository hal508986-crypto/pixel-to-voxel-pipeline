"""既存の比較図と動画から同一の見せ場の前後を取り出す。"""
from paths import *
from render import Image,ff,label,BG
from paths import read
import numpy as np
movie=Image.new('RGB',(1100,15*134),BG)
audit=[]
for i,(k,p) in enumerate(roots.items()):
    file=p/'plates'/('rounds.png' if k=='M' else 'comparison.png')
    im=Image.open(file);im.thumbnail((960,680));im.save('figures/'+k+'_reference.png')
    for j,tag in enumerate(['R1','R2','R3','R4','final']):
        clip={'M':'Punch','P':'Thrust','S':'Slash_01'}[k]
        d=read(p/'data'/(tag+'_poses.json'))
        meta=next(e for e in read('data/events.json') if e['style']==k and e['version']==tag and e['clip'].endswith('_'+clip))
        t=sum(d[x]['timeline'][-1][0] for x in list(d)[:list(d).index(clip)])+meta['hit']
        file=p/'showcase.mp4' if tag=='final' else p/'reviews'/(tag+'.mp4')
        frames=ff.read_frames(str(file));info=next(frames);w,h=info['size'];count=0
        y=(5*i+j)*134
        label(movie,7,y+60,k+' '+tag,14)
        for a,raw in enumerate(frames):
            count+=1
            if t-3<=a<=t+3:
                img=Image.frombytes('RGB',(w,h),raw);img.thumbnail((142,132));movie.paste(img,(94+142*(a-t+3),y))
        audit.append(dict(style=k,version=tag,source=file.relative_to(p).as_posix(),fps=info['fps'],frames=count,marker=t))
movie.save('figures/movie.png')
save('data/videos.json',audit)
