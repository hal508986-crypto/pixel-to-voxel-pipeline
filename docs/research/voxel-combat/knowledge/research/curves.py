from paths import *
from craft import *
import csv
u=np.linspace(0,1,301)
data={}
with open('data/easing.csv','w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f);w.writerow(['curve','u','progress','first','second'])
    for k in CURVES:
        rows=[]
        for x in zip(u,*[ease(k,u,d) for d in range(3)]):
            row=[float(v) if np.isfinite(v) else None for v in x];rows.append(row);w.writerow([k,*row])
        data[k]=rows
save('data/easing.json',data)
page="""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>区間補間</title>
<style>body{font:15px system-ui;max-width:960px;margin:20px auto;padding:10px;background:#142236;color:#e2eff6}select,input{margin:8px;font:inherit}canvas{width:100%}p{line-height:1.7}</style>
<h2>同じ原画を結ぶ二つの曲線</h2><span style="color:#67e8cb">●</span><select id="a"></select><span style="color:#ffb477">●</span><select id="b"></select><input id="u" type="range" min="0" max="300" value="180"><output></output><canvas width="950" height="650"></canvas><p>横軸は区間進捗。グラフは制御変数を表す。末端の実測値は含まない。表示範囲を超える加速度と未定義点は省略。step の進捗は階段状に見せるため垂直線を描く。</p><script>
const data=DATA,ctx=document.querySelector('canvas').getContext('2d'),[a,b]=document.querySelectorAll('select'),slider=document.querySelector('input')
for(let e of [a,b])for(let k of Object.keys(data))e.add(new Option(k,k))
a.value='snap';b.value='cross'
function draw(){
const i=+slider.value
document.querySelector('output').textContent='u = '+(i/300).toFixed(3)
ctx.clearRect(0,0,950,650);ctx.font='17px system-ui'
for(const [j,label,min,max] of [[1,'進捗',0,1],[2,'一次微分',0,2.6],[3,'二次微分',-20,10]]){
const top=(j-1)*216+38,y=v=>top+154*(max-v)/(max-min)
ctx.fillStyle='#ddeefa';ctx.fillText(label,12,top-12)
ctx.fillText(max,14,top+8);ctx.fillText(min,14,top+156)
ctx.fillStyle='#394f65';ctx.fillRect(65,top,870,1);ctx.fillRect(65,top+154,870,1);ctx.fillRect(65,y(0),870,1);ctx.fillRect(65+i*2.9,top,2,154)
for(let [k,c,x] of [[a.value,'#67e8cb',220],[b.value,'#ffb477',565]]){
ctx.strokeStyle=ctx.fillStyle=c;ctx.lineWidth=2.8;ctx.fillText(k+'   '+(data[k][i][j]?.toFixed(4)??'未定義'),x,top-12);ctx.beginPath()
let prev=null
data[k].forEach((r,l)=>{let v=r[j];if(v==null||v<min||v>max){prev=null;return}
if(prev==null)ctx.moveTo(65+l*2.9,y(v));else{if(k=='step')ctx.lineTo(65+l*2.9,y(prev));ctx.lineTo(65+l*2.9,y(v))}prev=v});ctx.stroke()
}}}
document.oninput=draw;draw()</script></html>"""
(SK/'references/curves.html').write_text(page.replace('DATA',json.dumps(data,separators=(',',':'))),encoding='utf8')
