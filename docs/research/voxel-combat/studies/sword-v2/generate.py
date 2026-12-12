from animate import *
from reference import make as reference
from concurrent.futures import ProcessPoolExecutor
TAGS='v1 R1 R2 R3 R4 final fixed short long raw_short raw_long same_A same_B same_C same_D fit_A fit_B fit_C fit_D'.split()
def job(tag):
    make(tag)
def models():
    for d in ['models','props','data','reviews','plates']:Path(d).mkdir(exist_ok=True)
    reference();block()
    with ProcessPoolExecutor(4) as pool:list(pool.map(job,TAGS[1:]))
if __name__=='__main__':models()
