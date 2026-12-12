import * as T from 'three'
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js'
const $=s=>document.getElementById(s)
const titles={v1:'v1 · 既存版',final:'v2 · 採用版',fixed:'固定骨格',short:'短剣 · 調整済',long:'長剣 · 調整済',raw_short:'短剣 · 無補正',raw_long:'長剣 · 無補正',R1:'第1版',R2:'第2版',R3:'第3版',R4:'第4版'}
const reference={Sword_Slash_01:[11],Sword_Slash_02:[11],Sword_Slash_03:[13],Sword_Combo:[9,18,27],Sword_Thrust:[10]}
for(const [key,label] of Object.entries({A:'固定',B:'分散移動',C:'先端目標',D:'肩主体'})){
 titles['same_'+key]='統一 '+key+' · '+label
 titles['fit_'+key]='個別 '+key+' · '+label
}

for(const id of ['a','b'])for(const [k,v] of Object.entries(titles))if(files[k])$(id).add(new Option(v,k))
const canvas=$('stage')
const renderer=new T.WebGLRenderer({canvas,antialias:false})
renderer.setClearColor(0x111e2a)
renderer.setScissorTest(true)
const camera=new T.OrthographicCamera(-1,1,1,-1,.01,80)
const loader=new GLTFLoader()
const target=new T.Vector3(0,.95,0)
let views=[],generation=0,angle=-52,pitch=21,t=0,running=true,previous=performance.now()
function dispose(v){
 v.scene.traverse(o=>{o.geometry?.dispose();o.material?.map?.dispose();o.material?.dispose()})
 v.mixer.stopAllAction()
}
async function load(id){
 const tag=$(id).value
 const raw=Uint8Array.from(atob(files[tag]),x=>x.charCodeAt(0))
 const buf=await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()
 const glb=await loader.parseAsync(buf,'')
 const scene=new T.Scene(),root=glb.scene
 scene.add(root,new T.HemisphereLight(0xf5f8ff,0x9fb1c3,1.8))
 const sun=new T.DirectionalLight(0xfffdf8,2.1)
 sun.position.set(-3,5,4)
 scene.add(sun)
 const sk=new T.SkeletonHelper(root)
 sk.material.depthTest=false;sk.renderOrder=10;scene.add(sk)
 const joints=[]
 root.traverse(o=>{if(o.isBone)joints.push([o,o.position.clone()])})
 const mixer=new T.AnimationMixer(root)
 return {id,root,scene,mixer,joints,glb,sk,trails:[]}
}
function pose(v,seconds){
 v.action.reset().play()
 v.mixer.setTime(Math.min(seconds,v.duration))
 v.root.updateMatrixWorld(true)
}
function setclip(){
 t=0
 for(const v of views){
   v.mixer.stopAllAction()
   const idx=v.glb.animations.findIndex(a=>a.name===$('clip').value)
   const clip=v.glb.animations[idx]
   v.duration=clip.duration
   v.peaks=v.glb.parser.json.animations[idx].extras?.peaks||(reference[clip.name]||[]).map(f=>[f])
   v.action=v.mixer.clipAction(clip)
   v.action.setLoop(T.LoopOnce,1);v.action.clampWhenFinished=true
   for(const line of v.trails){v.scene.remove(line);line.geometry.dispose();line.material.dispose()}
   const nodes=['Blade_Tip','Blade_Base'].map(n=>v.root.getObjectByName(n))
   const pts=nodes.map(()=>[])
   const count=Math.round(v.duration*192)
   for(let i=0;i<=count;i++){
     pose(v,v.duration*i/count)
     nodes.forEach((o,j)=>pts[j].push(o.getWorldPosition(new T.Vector3())))
   }
   v.speeds=pts[0].slice(1).map((p,i)=>p.distanceTo(pts[0][i])*70*count/v.duration)
   const ribbon=[]
   for(let i=1;i<=count;i++){
     if(!v.peaks.some(([f])=>i/8>=f-3&&i/8<=f+2))continue
     ribbon.push(pts[0][i-1],pts[1][i-1],pts[0][i],pts[1][i-1],pts[1][i],pts[0][i])
   }
   v.plane=new T.Mesh(new T.BufferGeometry().setFromPoints(ribbon),new T.MeshBasicMaterial({color:0x69e6f0,side:T.DoubleSide,transparent:true,opacity:.22,depthWrite:false}))
   v.scene.add(v.plane)
   v.trails=pts.map((p,j)=>{
     const line=new T.Line(new T.BufferGeometry().setFromPoints(p),new T.LineBasicMaterial({color:[0x69ffe2,0x8fc6ff,0xffb269,0xff83b1][j],depthTest:false,transparent:true,opacity:.9}))
     line.renderOrder=11;v.scene.add(line);return line
   })
   v.trails.push(v.plane)
 }
}
async function pair(a,b){
 if(a){$('a').value=a;$('b').value=b}
 const ticket=++generation
 $('err').textContent='GLB 読み込み中…'
 try{
    const vs=await Promise.all([load('a'),load('b')])
    if(generation!==ticket){vs.forEach(dispose);return}
    views.forEach(dispose);views=vs
    if(!$('clip').length){
       for(const c of views[1].glb.animations.slice(4).concat(views[1].glb.animations.slice(0,4)))$('clip').add(new Option(c.name,c.name))
       $('clip').value='Sword_Combo'
    }
    if(views.some(v=>!v.glb.animations.some(a=>a.name===$('clip').value)))$('clip').value='Sword_Combo'
    setclip();$('err').textContent=''
 }catch(e){$('err').textContent='GLB 読み込み失敗　'+e;console.error(e)}
}
function duration(){return $('sync').value==='impact'&&views.length?views[1].duration:Math.max(...views.map(v=>v.duration),.01)}
function localTime(v,d){
 if($('sync').value==='time')return Math.min(t,v.duration)
 if($('sync').value==='phase')return t/d*v.duration
 const keys=x=>[0,...x.peaks.map(p=>p[0]/24).filter(p=>p>0&&p<x.duration),x.duration]
 const a=keys(views[1]),b=keys(v)
 if(a.length!==b.length)return t/d*v.duration
 const j=Math.max(1,a.findIndex(s=>s>=t))
 return b[j-1]+(b[j]-b[j-1])*(t-a[j-1])/(a[j]-a[j-1])
}
$('sync').onchange=()=>{t=Math.min(t,duration())}
function draw(now){
 const dt=Math.min((now-previous)/1000,.1);previous=now
 requestAnimationFrame(draw)
 if(!views.length)return
 const d=duration()
 if(running)t=(t+dt*Number($('speed').value))%d
 const w=canvas.clientWidth&~1,h=canvas.clientHeight
 if(canvas.width!==w||canvas.height!==h)renderer.setSize(w,h,false)
 const air=['Swordsman_JumpSlash'].includes($('clip').value)
 const half=w/2,px=Number($('size').value)||Math.min(half*.388,h*(air?.34:.455))
 target.set(0,air?1.43:.94,.12)
 camera.left=-.8*half/px;camera.right=-camera.left;camera.top=.8*h/px;camera.bottom=-camera.top
 camera.position.setFromSphericalCoords(8,(90-pitch)*Math.PI/180,angle*Math.PI/180).add(target)
 camera.lookAt(target);camera.updateProjectionMatrix()
 views.forEach((v,i)=>{
   const sec=localTime(v,d)
   pose(v,sec)
   v.sk.visible=$('bones').checked
   for(const l of v.trails)l.visible=$('path').checked
   const gap=Math.max(...v.joints.filter(([o])=>!['Root','Pelvis','Weapon_R'].includes(o.name)).map(([o,p])=>o.position.distanceTo(p)*70))
   v.plane.visible=$('plane').checked
   const speed=v.speeds[Math.min(v.speeds.length-1,Math.floor(sec*192))]
   v.sec=sec
   $('s'+v.id).textContent=(sec*24).toFixed(1)+' f  ·  '+gap.toFixed(2)+' vox · '+Math.round(speed)+' vox/s'
   renderer.setViewport(i*half,0,half,h);renderer.setScissor(i*half,0,half,h);renderer.render(v.scene,camera)
 })
 const g=$('graph');g.hidden=!$('speedplot').checked;g.style.display=g.hidden?'none':'block'
 if(!g.hidden){
   g.width=w;g.height=64
   const c=g.getContext('2d'),top=Math.max(1,...views.flatMap(v=>v.speeds))
   views.forEach((v,j)=>{
     const x=u=>j*half+u*half
     c.strokeStyle=j?'#70efd6':'#8fc6ff';c.beginPath()
     v.speeds.forEach((s,i)=>c.lineTo(x(i/v.speeds.length),61-54*s/top));c.stroke()
     c.fillStyle='#fbad59';for(const [f] of v.peaks)c.fillRect(x(f/24/v.duration),0,1,64)
     c.fillStyle='white';c.fillRect(x(v.sec/v.duration),0,1.5,64)
   })
 }
 $('line').value=t/d
 $('readout').textContent=t.toFixed(2)+' / '+d.toFixed(2)+' s'
}
function play(b){running=b;$('play').textContent=b?'停止':'再生'}
function step(n){play(false);t=Math.max(0,Math.min(duration(),(Math.round(t*24)+n)/24))}
$('play').onclick=()=>play(!running)
$('prev').onclick=()=>step(-1);$('next').onclick=()=>step(1)
$('peak').onclick=()=>{
 play(false)
 const v=views[1];if(!v)return
 const points=v.peaks.map(a=>a[0]/24*($('sync').value==='phase'?duration()/v.duration:1))
 t=points.find(p=>p>t+.01)??points[0]??duration()/2
}
$('line').oninput=()=>{play(false);t=Number($('line').value)*duration()}
$('clip').onchange=()=>{
 if($('clip').value.startsWith('Swordsman_')&&views.some(v=>v.glb.animations.length===13)){
   for(const id of ['a','b'])if($(id).value==='v1')$(id).value='fixed'
   pair()
 }else setclip()
}
$('a').onchange=$('b').onchange=()=>pair()
$('ab').onclick=()=>pair('v1','final')
$('rigid').onclick=()=>pair('fixed','final')
$('compare').onclick=()=>pair('short','long')
$('view').onchange=()=>{[angle,pitch]=$('view').value.split(',').map(Number)}
canvas.onpointerdown=e=>canvas.setPointerCapture(e.pointerId)
canvas.onpointermove=e=>{if(canvas.hasPointerCapture(e.pointerId)){angle-=e.movementX*.45;pitch=Math.max(-85,Math.min(85,pitch+e.movementY*.4))}}
window.onkeydown=e=>{
 if(['INPUT','SELECT','BUTTON'].includes(e.target.tagName))return
 if(e.code==='Space'){e.preventDefault();play(!running)}
 if(e.code==='ArrowRight')step(1)
 if(e.code==='ArrowLeft')step(-1)
}
pair('v1','final');requestAnimationFrame(draw)
