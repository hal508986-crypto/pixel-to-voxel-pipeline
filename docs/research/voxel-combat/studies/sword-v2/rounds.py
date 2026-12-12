def refine(tag,n,p,s,mode):
    if tag=='R1':return p,s,mode
    p['ready']['blade'][:]=[19,32,9]
    p['breath']['blade'][:]=[21,30,12]
    p['low']['blade'][:]=[-89,-12,132]
    p['rise']['blade'][:]=[6,17,138]
    p['sky']['blade'][:]=[23,69,132]
    p['dive']['feet'][3]=.53
    p['air']['feet'][3]=.73
    p['tower']['blade'][:]=[-79,74,32]
    if n=='DashSlash':
        for k in ('open','arc','wide','curl'):
            p[k]['body'][4]+=14
            p[k]['body'][1]+=4
        p['arc']['feet'][:2]=[16,0]
        p['wide']['feet'][:2]=[16,0]
        p['curl']['feet'][:2]=[7,6]
        p['open']['feet'][:2]=[8,7]
        p['arc']['blade'][:]=[7,3,62]
        p['wide']['blade'][:]=[48,-12,68]
    if n=='Combo':
        s='0ready 5coil 8cut 10end 14low 17rise 20sky 22sky 26open 30arc 33wide 36wide 40curl 45ready'
    if n=='Thrust':s='0ready 6load 8step 11drive 14drive 17back 22ready 23ready'
    if tag=='R2':return p,s,mode
    p['earth']['blade'][1]=-21
    p['run']['blade'][1]=16
    p['pass']['blade'][1]=6
    p['cut']['blade'][:]=[9,2,38]
    p['rise']['blade'][:]=[12,19,129]
    p['low']['blade'][:]=[-102,-10,116]
    p['arc']['blade'][0]=4
    if n=='Combo':
        s='0ready 5coil 8cut 10end 14low 17rise 19sky 21sky 24open 28arc 31wide 35wide 38curl 43ready'
    if n=='DashSlash':
        p['open']['blade'][:]=[-118,-2,70]
        p['wide']['blade'][:]=[52,-16,68]
    if tag=='R3':return p,s,mode
    p['dive']['blade'][:]=[19,-32,26]
    p['dive']['arm'][2]=-16
    p['air']['blade'][:]=[-86,77,27]
    p['end']['blade'][0]=30
    p['earth']['blade'][1]=-17
    p['earth']['arm'][2]=-22
    p['coil']['blade'][:]=[-39,73,28]
    p['cut']['blade'][:]=[14,0,38]
    p['low']['blade'][2]=109
    p['rise']['blade'][2]=119
    p['sky']['blade'][:]=[21,70,144]
    if n=='Combo':
        s='0ready 5coil 8cut 10end 13low 16rise 18sky 20sky 24open 27arc 30wide 34wide 38curl 43ready'
    if n=='DashSlash':
        p['wide']['left'][:]=[135,-23,146,-4]
        p['wide']['body'][4]=33
        p['wide']['blade'][1]=-11
    if tag=='R4':return p,s,mode
    if n=='Combo':
        s='0ready 5coil 8cut 10end 14low 17rise 19sky 21sky 24open 28arc 31wide 35wide 38curl 43ready'
        p['open']['blade'][0]=-118
        p['low']['blade'][2]=124
    if n in ('Slash_01','Combo'):
        p['coil']['blade'][:]=[-18,79,24]
        p['coil']['arm'][2]=-54
    p['air']['blade'][:]=[-32,82,23]
    p['tower']['blade'][:]=[-24,84,20]
    p['hammer']['blade'][0]=10
    p['drive']['blade'][1]=5
    p['drive']['body'][4]=22
    p['drive']['arm'][1]=-12
    if n=='DashSlash':
        p['wide']['blade'][1]=-16
        p['wide']['left'][:]=[143,-18,160,4]
        s='0run 5open 9arc 12wide 13wide 17curl 22ready'
    if tag in ('fixed','fit_A'):
        for key in ('cut','rise','arc','drive'):
            p[key]['body'][4]+=4
            p[key]['arm'][0]+=5
    if tag=='fit_B':
        for k in ('cut','rise','arc','drive'):p[k]['power'][...]=.85;p[k]['body'][3]-=8
    if tag=='fit_C':
        for k in ('cut','rise','arc','drive'):p[k]['arm'][2]+=9;p[k]['body'][1]+=2
    if tag=='long':
        for k in ('earth','end','land','wide','dive'):
            p[k]['blade'][1]+=6
    if tag=='short':
        if n=='DashSlash':p['open']['arm'][2]=-83
        for k in p:
            p[k]['twist']=p[k]['power']*0.
        if n=='Combo':
            for k in ('cut','end','low','rise'):p[k]['twist']+=20
        if n=='Thrust':
            for k in ('step','drive'):p[k]['twist']+=20
        for k in ('cut','arc','rise','drive','dive'):
            p[k]['body'][4]+=3
            p[k]['body'][3]+=4
    if not tag.startswith(('same_','fit_')) and n in ('Idle','Walk','Dash','Guard','Slash_02'):mode='A'
    return p,s,mode
