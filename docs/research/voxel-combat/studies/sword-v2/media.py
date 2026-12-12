from stage import *
if __name__=='__main__':
    for tag in ('v1','R1','R2','R3','R4','final'):
        sequence(tag);reel([tag],'reviews/'+tag+'.mp4')
    reel(['final'],'showcase.mp4',size=(1080,960))
    reel(['final'],'slow.mp4',slow=4,size=(960,864))
    reel(['v1','final'],'reviews/comparison.mp4',names=list(names)[:9],size=(1440,640))
    reel(['short','final','long'],'reviews/lengths.mp4',names=FOCUS,size=(1536,510))
