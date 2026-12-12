"""通常速度のMP4から24 fps の全コマを順に復号。1行は1秒。"""
from render import *
def frames(tag):
    source=ff.read_frames('reviews/'+tag+'.mp4',pix_fmt='rgb24')
    meta=next(source)
    assert meta['fps']==24
    out=Image.new('RGB',(24*78,16*78),BG)
    for i,b in enumerate(source):
        pic=Image.frombytes('RGB',meta['size'],b).crop((140,40,660,560)).resize((78,78))
        out.paste(pic,(i%24*78,i//24*78))
    out.save('reviews/'+tag+'_24fps.png')
if __name__=='__main__':
    for tag in sys.argv[1:]:frames(tag)
