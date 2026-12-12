from generate import TAGS,ProcessPoolExecutor
from audit import *
if __name__=='__main__':
    with ProcessPoolExecutor(3) as pool:list(pool.map(audit,TAGS))
