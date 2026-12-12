"""原画の時間区分と集計窓の感度を、オフラインで比較する。"""
from paths import *
clips=['Martial_Punch','Spear_Thrust','Sword_Slash_01']
phases=read('data/phases.json')
rows=[]
for name in clips:
    r=next(x for x in phases if x['clip']==name)
    h=int(r['markers_f']);a,b=map(int,r['hold_ranges_f'].split('-'))
    rows.append([r['preparation_f'],h,a,b,r['end_f']])
measure=read('data/sensitivity.json')
vals=[[next(x for x in measure if x['clip']==c and x['version']==v) for v in (base,'final')] for c,base in zip(clips,['R1','R1','v1'])]
page="""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>主要姿勢と速度の読み方</title>
<style>
body{margin:0;font:14px/1.55 var(--font-sans,system-ui);color:var(--foreground,#2c3748);font-variant-numeric:tabular-nums}
*{box-sizing:border-box}header,.legend,.top,.name,.sel{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
header,.name,.top{justify-content:space-between}header,.top{font-weight:650}small,.note{color:var(--muted-foreground,#53657a);font-size:12px;font-weight:400}
.legend{font-size:12px;margin:8px 0;gap:4px 13px}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px}
.b{position:relative;height:16px;margin:4px 0 8px;display:flex;background:repeating-linear-gradient(to right,var(--border,#dee3e9) 0 1px,transparent 1px 15.384615%)}
.b span{height:100%}.b em{position:absolute;height:24px;top:-4px;border-left:2px solid var(--foreground,#202b3a)}
.b em:after{content:"";position:absolute;width:7px;height:7px;transform:rotate(45deg);background:var(--foreground,#202b3a);top:-2px;left:-4.5px}
.c0{background:var(--chart-2,#85b8b2)}.c1{background:var(--chart-1,#3080cd)}.c2{background:var(--chart-4,#9974c7)}.c3{background:var(--chart-3,#da9232)}.c4{background:var(--muted-foreground,#8a95a2);opacity:.42}
.top{border-top:1px solid var(--border,#ddd);padding-top:10px;margin-top:14px}
button{font:inherit;font-size:12px;border:1px solid var(--border,#999);background:transparent;color:inherit;padding:4px 9px;border-radius:6px;cursor:pointer}button[aria-pressed=true]{background:var(--foreground,#202b3a);color:var(--background,#fff)}
table{width:100%;border-collapse:collapse;margin:5px 0}td,th{font-weight:400;font-size:13px;text-align:right;padding:3px 0}th{font-size:12px}th:first-child,td:first-child{text-align:left}
</style><header>採用版の主要姿勢と保持区間<small>24 fps ・ 全行共通の時間軸</small></header>
<div class="legend"></div><section></section>
<div class="top">速度集中率と集計の基準時刻<div class="sel"><button>1f 前</button><button>打点</button><button>1f 後</button></div></div>
<table><thead><tr><th>対象</th><th>比較元</th><th>採用版</th><th>差（pt）</th></tr></thead><tbody></tbody></table>
<div class="note">直前4fの速度のうち、最後の2fに集まった割合。選択すると集計窓だけが移動します。剣士v1の打点は推定です。</div>
<script>
const rows=ROWS,vals=VALS,names=['武闘家　Punch','槍兵　Thrust','剣士　Slash 01']
document.querySelector('.legend').innerHTML=['予備','加速','通過後','保持','回収'].map((n,i)=>'<span><i class="c'+i+'"></i>'+n+'</span>').join('')+'<span>◆ 打点</span>'
document.querySelector('section').innerHTML=rows.map((r,i)=>'<div class="name"><strong>'+names[i]+'</strong><small>打点 '+r[1]+'f　保持 '+r[2]+'–'+r[3]+'f　全 '+r[4]+'f</small></div><div class="b">'+r.map((f,j)=>'<span class="c'+j+'" style="width:'+(f-(r[j-1]||0))*100/26+'%"></span>').join('')+'<em style="left:'+r[1]*100/26+'%"></em></div>').join('')
const buttons=[...document.querySelectorAll('button')]
function show(i){const k=['before','at','after'][i]
buttons.forEach((b,j)=>b.setAttribute('aria-pressed',i===j))
document.querySelector('tbody').innerHTML=vals.map(([x,y],j)=>{const a=x[k]*100,b=y[k]*100
return '<tr><td>'+names[j].split('　')[0]+' <small>'+x.version+'</small></td><td>'+a.toFixed(1)+'%</td><td>'+b.toFixed(1)+'%</td><td>'+(b>a?'+':'')+(b-a).toFixed(1)+'</td></tr>'}).join('')}
buttons.forEach((b,i)=>b.onclick=()=>show(i));show(1)
</script></html>"""
Path('comparison.html').write_text(page.replace('ROWS',json.dumps(rows)).replace('VALS',json.dumps(vals)),encoding='utf8')
