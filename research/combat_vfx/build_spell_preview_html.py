"""全 5 種広域大魔法（ARCANA 01..04 + HolyCross 05）を単一オフライン HTML プレビューへビルドする。

外部 CDN・npm・Three.js 依存ゼロの純 WebGL2 描画（動的点光源 2 灯＋4 段ブルーム＋月夜聖堂ステージ＋
SRPG AoE マス枠＋1..5 術切替＋タイムラインシーク）を 1 枚の HTML に封入する。
"""
from __future__ import annotations

import argparse
import base64
import gzip
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
NATIVE_DIR = Path(__file__).resolve().parent / "native"
BAKER_CPP = NATIVE_DIR / "bake_grand_spells.cpp"


def _find_vcvars64() -> Path:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft Visual Studio"
        / "Installer"
        / "vswhere.exe",
    ]
    vswhere = shutil.which("vswhere.exe")
    if vswhere:
        candidates.insert(0, Path(vswhere))
    for vw in candidates:
        if vw.exists():
            res = subprocess.run(
                [
                    str(vw),
                    "-latest",
                    "-products",
                    "*",
                    "-requires",
                    "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                    "-property",
                    "installationPath",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            vs_root = res.stdout.strip()
            if vs_root:
                vc = Path(vs_root) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
                if vc.exists():
                    return vc
    raise FileNotFoundError("Visual Studio MSVC x64 (vcvars64.bat) not found.")


def bake_all_spells() -> tuple[list[dict], bytes]:
    """bake_grand_spells.cpp を MSVC C++17 でビルド＆実行し、メタ JSON と 48Hz 生バイナリを返す。"""
    vcvars = _find_vcvars64()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        exe = tmp / "bake_grand_spells.exe"
        frames_bin = tmp / "frames.bin"
        bat = tmp / "compile.bat"
        bat.write_text(
            f'@echo off\r\n'
            f'call "{vcvars}" >nul\r\n'
            f'cl /nologo /utf-8 /std:c++17 /O2 /EHsc /I"{NATIVE_DIR}" '
            f'"{BAKER_CPP}" /Fo"{tmp}\\\\" /Fe"{exe}"\r\n',
            encoding="ascii",
        )
        subprocess.run(["cmd.exe", "/d", "/c", str(bat)], check=True)
        run_res = subprocess.run(
            [str(exe), str(frames_bin)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        meta = json.loads(run_res.stdout)
        raw = frames_bin.read_bytes()
        return meta, raw


HTML_TEMPLATE = r"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>ARCANA + HOLY CROSS | 五境魔術録 (WebGL2 Lighting Preview)</title>
<style>
:root{--gold:#e2c78d;--dim:#98a7bc;--glint:#ffe388;color-scheme:dark}
*{box-sizing:border-box}
body{background:#091323;color:#f5edde;margin:0;font:14px "Yu Gothic UI","Noto Sans CJK JP",sans-serif;overflow:hidden;user-select:none}
button,input{font:inherit;color:inherit;cursor:pointer;touch-action:manipulation}
#stage{width:100vw;height:100dvh;display:block;touch-action:none}
button{background:transparent;border:none;outline-offset:3px}
button:hover,button:focus-visible{color:#fff;background:#bfcdf012}
#app{position:fixed;inset:0;pointer-events:none;display:grid;grid-template-rows:auto 1fr auto;padding:clamp(14px,2.8vw,34px);background:linear-gradient(180deg,#0711207a,transparent 22%,transparent 65%,#050b18c4 98%)}
#app button,#app input{pointer-events:all}
#top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}
.brand,small,.mono{font-family:ui-monospace,Consolas,monospace;letter-spacing:.2em;font-size:11px}
.brand{color:var(--gold);display:flex;align-items:center;gap:10px}
.brand:before{content:'';display:inline-block;width:7px;height:7px;transform:rotate(45deg);background:var(--gold);outline:1px solid var(--gold);outline-offset:3px;margin-left:4px}
h1{margin:8px 0 3px;font:600 clamp(24px,3.2vw,46px) "Yu Mincho","Noto Serif CJK JP",serif;letter-spacing:.12em;text-shadow:0 2px 18px #000}
#en{font:italic 16px Georgia,serif;color:#cfdaed;letter-spacing:.03em}
#tools{display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end}
button.tool{color:#d8dfec;padding:7px 12px;border:1px solid #a2b3d43a;background:#0b152ab8;border-radius:4px;font-size:12px}
.tool[aria-pressed=true],.tool:hover{border-color:var(--gold);color:var(--gold)}
#panel{align-self:end;justify-self:center;width:min(960px,100%);background:#080e1df2;border:1px solid #9eadc145;box-shadow:0 12px 60px #050a1c66;border-radius:8px;pointer-events:all}
#tabs{display:grid;grid-template-columns:repeat(5,1fr);gap:0;border-bottom:1px solid #a6b4db29}
.tab{padding:12px 8px;display:flex;gap:9px;justify-content:center;align-items:center;color:#acb6c9;text-align:left;position:relative;border-right:1px solid #a6b4db24}
.tab:last-child{border:0}
.tab .spell{display:block;font-family:"Yu Mincho","Noto Serif CJK JP",serif;letter-spacing:.08em;font-size:16px;font-weight:600}
.tab svg{width:30px;height:30px;flex-shrink:0}
.tab[aria-pressed=true]{color:var(--glint);background:linear-gradient(170deg,color-mix(in srgb,var(--glint) 16%,transparent),transparent);box-shadow:inset 0 2px var(--glint)}
.tab[aria-pressed=true] .spell{color:#fff4de}
small{display:block;color:var(--dim);font:11px sans-serif;letter-spacing:.05em;margin-top:3px}
#controls{display:flex;align-items:center;gap:6px;padding:9px 14px}
#controls button{color:#e6e9ef;padding:4px 8px;line-height:20px;white-space:nowrap;font-size:13px}
#controls button[aria-pressed=true]{color:var(--gold)}
#play{width:36px;font-weight:700}
#timeline{position:relative;flex:1;height:24px;display:flex;align-items:center;margin:0 8px}
input[type=range]{width:100%;accent-color:var(--glint);margin:0;height:4px;z-index:2}
#ticks{position:absolute;inset:0;pointer-events:none}
#ticks i{width:5px;height:5px;background:#fbdfac;transform:rotate(45deg);position:absolute;top:1px;box-shadow:0 0 3px #9b6419}
#frame{letter-spacing:.02em;font-size:12px;color:#b5c7df;width:110px;text-align:center}
#stats{position:absolute;bottom:calc(clamp(14px,2.8vw,34px) + 128px);left:50%;transform:translateX(-50%);font-size:11px;letter-spacing:.08em;white-space:nowrap;padding:5px 12px;color:#c2d4eb;background:#070e1c99;border-radius:4px;text-shadow:0 1px 5px #000}
#loading{position:fixed;inset:0;display:grid;place-content:center;background:#071222;color:var(--gold);letter-spacing:.12em;z-index:20}
[hidden]{display:none!important}
@media(max-width:780px){
 #tabs{grid-template-columns:repeat(5,1fr)}
 .tab{flex-direction:column;gap:4px;padding:8px 2px;text-align:center}
 .tab .spell{font-size:13px}
 .tab svg{width:22px;height:22px}
 small{font-size:9px}
 #stats{bottom:148px}
}
</style>
</head>
<body>
<canvas id="stage"></canvas>
<main id="app">
  <div id="top">
    <header>
      <div class="brand">VOXEL GRAND SPELLS / <span id="num">05</span></div>
      <h1 id="title"></h1>
      <div id="en"></div>
    </header>
    <div id="tools">
      <button id="lights" class="tool" aria-pressed="true" title="動的点光源 (L)">光源</button>
      <button id="range" class="tool" aria-pressed="true" title="SRPG 範囲マス (T)">範囲</button>
      <button id="glow" class="tool" aria-pressed="true" title="4段ブルーム光彩 (G)">光彩</button>
      <button id="reduce" class="tool" aria-pressed="false">光量控えめ</button>
      <button id="home" class="tool" title="視点をリセット">視点リセット</button>
    </div>
  </div>
  <div id="stats" class="mono"></div>
  <div id="panel">
    <div id="tabs"></div>
    <div id="controls">
      <button id="replay" title="最初から再生 (R)">↻</button>
      <button id="play" aria-label="再生/一時停止">Ⅱ</button>
      <div id="timeline"><input type="range" min="0" max="288" value="0" id="seek" step="1" aria-label="フレーム"><div id="ticks"></div></div>
      <span id="frame" class="mono">0.00 s / f0</span>
      <button id="speed">1×</button>
      <button id="repeat" aria-pressed="true">反復</button>
    </div>
  </div>
</main>
<div id="loading">VOXEL GRAND SPELLS · 読み込み中</div>
<script>
const SPELLS=__SPELLS__;
const BAKED="__BAKED__";
const DEFAULT_INDEX=__DEFAULT_INDEX__;
</script>
<script>
(() => {
"use strict";
const $=id=>document.getElementById(id);
const canvas=$('stage');
const gl=canvas.getContext('webgl2',{antialias:false,alpha:false,preserveDrawingBuffer:true,powerPreference:'high-performance'});
if(!gl){$('loading').textContent='WebGL2 が利用できません';return;}

const ICONS=[
  'M20 33L17 20 6 15 2 6 15 12 20 19 25 12 38 6 34 15 23 20 20 33ZM10 22L16 25 20 37 24 25 30 22M18 12L20 4 22 12',
  'M20 2V38 M4.4 11L35.6 29 M4.4 29L35.6 11 M15 6L20 11 25 6M15 34L20 29 25 34M5 17L11 15 10 8 M30 32L29 25 35 23',
  'M24 3L9 23 19 22 16 37 31 15 21 17ZM9 12L10 6 16 5 M31 28L30 34 24 35',
  'M7 21 A13 13 0 1 1 9 27 M12 19 A8 8 0 1 1 16 27 M5 23Q-4 35 20 24T35 15 M25 4L28 10 34 12 28 14 25 20 23 14 17 12 23 10Z',
  'M20 3V37 M6 16H34 M14 10L20 6 26 10 M11 24C7 19 6 14 9 10 M29 24C33 19 34 14 31 10 M20 11A5 5 0 1 0 20 21A5 5 0 1 0 20 11Z'
];

// --- Math helpers ---
const hexToRgb=h=>[parseInt(h.slice(0,2),16)/255,parseInt(h.slice(2,4),16)/255,parseInt(h.slice(4,6),16)/255];
const clamp=(x,a,b)=>x<a?a:x>b?b:x;
const smoothstep=(a,b,x)=>{const t=clamp((x-a)/(b-a),0,1);return t*t*(3-2*t);};

function mat4Mul(out,a,b){
  for(let c=0;c<4;c++){
    const b0=b[c*4],b1=b[c*4+1],b2=b[c*4+2],b3=b[c*4+3];
    out[c*4  ]=a[0]*b0+a[4]*b1+a[8]*b2+a[12]*b3;
    out[c*4+1]=a[1]*b0+a[5]*b1+a[9]*b2+a[13]*b3;
    out[c*4+2]=a[2]*b0+a[6]*b1+a[10]*b2+a[14]*b3;
    out[c*4+3]=a[3]*b0+a[7]*b1+a[11]*b2+a[15]*b3;
  }
  return out;
}
function mat4Ortho(l,r,b,t,n,f){
  const m=new Float32Array(16);
  m[0]=2/(r-l); m[5]=2/(t-b); m[10]=-2/(f-n);
  m[12]=-(r+l)/(r-l); m[13]=-(t+b)/(t-b); m[14]=-(f+n)/(f-n); m[15]=1;
  return m;
}
function mat4LookAt(eye,tgt){
  let zx=eye[0]-tgt[0],zy=eye[1]-tgt[1],zz=eye[2]-tgt[2];
  let zl=Math.hypot(zx,zy,zz)||1; zx/=zl; zy/=zl; zz/=zl;
  let xx=zz,xy=0,xz=-zx; // cross((0,1,0), z)
  let xl=Math.hypot(xx,xy,xz)||1; xx/=xl; xz/=xl;
  const yx=zy*xz-zz*xy, yy=zz*xx-zx*xz, yz=zx*xy-zy*xx;
  const m=new Float32Array(16);
  m[0]=xx; m[1]=yx; m[2]=zx; m[3]=0;
  m[4]=xy; m[5]=yy; m[6]=zy; m[7]=0;
  m[8]=xz; m[9]=yz; m[10]=zz; m[11]=0;
  m[12]=-(xx*eye[0]+xy*eye[1]+xz*eye[2]);
  m[13]=-(yx*eye[0]+yy*eye[1]+yz*eye[2]);
  m[14]=-(zx*eye[0]+zy*eye[1]+zz*eye[2]);
  m[15]=1;
  return m;
}

// Writes 16-float column-major transform + 4-float rgba(lit) into buf at instance offset idx*20
function writeEulerBox(buf,idx,px,py,pz,sx,sy,sz,ry,r,g,b,lit){
  const o=idx*20, c=Math.cos(ry), s=Math.sin(ry);
  buf[o]=c*sx;   buf[o+1]=0;  buf[o+2]=-s*sx; buf[o+3]=0;
  buf[o+4]=0;    buf[o+5]=sy; buf[o+6]=0;     buf[o+7]=0;
  buf[o+8]=s*sz; buf[o+9]=0;  buf[o+10]=c*sz; buf[o+11]=0;
  buf[o+12]=px;  buf[o+13]=py;buf[o+14]=pz;   buf[o+15]=1;
  buf[o+16]=r;   buf[o+17]=g; buf[o+18]=b;    buf[o+19]=lit;
}

// Exact shortest-arc quaternion rotation from (0,1,0) -> unit axis (ax,ay,az)
function writeAxisBox(buf,idx,px,py,pz,sx,sy,sz,ax,ay,az,r,g,b,lit){
  const o=idx*20;
  const len=Math.hypot(ax,ay,az);
  let nx=0,ny=1,nz=0;
  if(len>1e-5){nx=ax/len;ny=ay/len;nz=az/len;}
  let m00=1,m01=0,m02=0, m10=0,m11=1,m12=0, m20=0,m21=0,m22=1;
  if(ny<-0.9999){
    m11=-1; m22=-1;
  }else if(ny<0.999999){
    // q = normalize(cross((0,1,0), n), 1 + ny) = (nz, 0, -nx, 1+ny)
    let qx=nz, qz=-nx, qw=1+ny;
    const ql=Math.hypot(qx,qz,qw)||1;
    qx/=ql; qz/=ql; qw/=ql;
    const xx=qx*qx, zz=qz*qz, xz=qx*qz, xw=qx*qw, zw=qz*qw;
    m00=1-2*zz; m01=-2*zw;    m02=2*xz;
    m10=2*zw;   m11=1-2*(xx+zz); m12=-2*xw;
    m20=2*xz;   m21=2*xw;     m22=1-2*xx;
  }
  buf[o  ]=m00*sx; buf[o+1 ]=m10*sx; buf[o+2 ]=m20*sx; buf[o+3 ]=0;
  buf[o+4]=m01*sy; buf[o+5 ]=m11*sy; buf[o+6 ]=m21*sy; buf[o+7 ]=0;
  buf[o+8]=m02*sz; buf[o+9 ]=m12*sz; buf[o+10]=m22*sz; buf[o+11]=0;
  buf[o+12]=px;    buf[o+13]=py;     buf[o+14]=pz;     buf[o+15]=1;
  buf[o+16]=r;     buf[o+17]=g;      buf[o+18]=b;      buf[o+19]=lit;
}

// --- WebGL2 Shaders ---
function compile(type,src){
  const s=gl.createShader(type); gl.shaderSource(s,src); gl.compileShader(s);
  if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
  return s;
}
function link(vs,fs){
  const p=gl.createProgram();
  gl.attachShader(p,compile(gl.VERTEX_SHADER,vs));
  gl.attachShader(p,compile(gl.FRAGMENT_SHADER,fs));
  gl.linkProgram(p);
  if(!gl.getProgramParameter(p,gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  return p;
}

const progBox=link(`#version 300 es
precision highp float;
layout(location=0) in vec3 aPos;
layout(location=1) in vec3 aNorm;
layout(location=2) in vec4 iCol0;
layout(location=3) in vec4 iCol1;
layout(location=4) in vec4 iCol2;
layout(location=5) in vec4 iCol3;
layout(location=6) in vec4 iColorLit;
uniform mat4 uVP;
out vec3 vWorldPos;
out vec3 vWorldNorm;
out vec4 vColorLit;
void main(){
  mat4 M=mat4(iCol0,iCol1,iCol2,iCol3);
  vec4 wp=M*vec4(aPos,1.0);
  vWorldPos=wp.xyz;
  // Normalize column axes for uniform normal transform across non-uniform box scales
  vec3 c0=normalize(iCol0.xyz+vec3(1e-7,0.0,0.0));
  vec3 c1=normalize(iCol1.xyz+vec3(0.0,1e-7,0.0));
  vec3 c2=normalize(iCol2.xyz+vec3(0.0,0.0,1e-7));
  vWorldNorm=normalize(mat3(c0,c1,c2)*aNorm);
  vColorLit=iColorLit;
  gl_Position=uVP*wp;
}`,`#version 300 es
precision highp float;
in vec3 vWorldPos;
in vec3 vWorldNorm;
in vec4 vColorLit;
uniform vec3 uCamPos;
uniform vec3 uSpellPos;
uniform vec3 uSpellCol;
uniform float uSpellPow;
uniform vec3 uWandPos;
uniform vec3 uWandCol;
uniform float uWandPow;
uniform float uLightsOn;
out vec4 fragColor;
void main(){
  vec3 base=vColorLit.rgb;
  if(vColorLit.a<0.5){
    fragColor=vec4(base,1.0);
    return;
  }
  vec3 N=normalize(vWorldNorm);
  // Moonlit hemisphere + directional light
  vec3 hemi=mix(vec3(0.28,0.34,0.50),vec3(0.76,0.85,1.0),N.y*0.5+0.5)*0.66;
  vec3 moonDir=normalize(vec3(-6.0,10.0,2.5));
  float ndl=max(dot(N,moonDir),0.0);
  vec3 col=base*(hemi+vec3(0.68,0.82,1.0)*ndl*0.68);
  if(uLightsOn>0.5){
    // Dynamic Spell PointLight (tracks active impact tile!)
    vec3 toS=uSpellPos-vWorldPos;
    float dS=length(toS);
    float attS=uSpellPow/(1.0+0.18*dS+0.095*dS*dS);
    float wrapS=max(0.0,(dot(N,toS/max(dS,1e-4))+0.35)/1.35);
    col+=base*uSpellCol*attS*wrapS;
    // Dynamic Caster Wand PointLight
    vec3 toW=uWandPos-vWorldPos;
    float dW=length(toW);
    float attW=uWandPow/(1.0+0.35*dW+0.28*dW*dW);
    float wrapW=max(0.0,(dot(N,toW/max(dW,1e-4))+0.3)/1.3);
    col+=base*uWandCol*attW*wrapW;
  }
  // Subtle midnight shrine horizon fog
  float dist=length(uCamPos-vWorldPos);
  float fog=1.0-exp(-0.00018*dist*dist);
  col=mix(col,vec3(0.06,0.10,0.19),clamp(fog,0.0,0.45));
  fragColor=vec4(col,1.0);
}`);

const quadVS=`#version 300 es
precision highp float;
out vec2 vUv;
void main(){
  vec2 p=vec2((gl_VertexID==1)?3.0:-1.0,(gl_VertexID==2)?3.0:-1.0);
  vUv=p*0.5+0.5;
  gl_Position=vec4(p,0.0,1.0);
}`;
const progDown=link(quadVS,`#version 300 es
precision highp float;
in vec2 vUv;
uniform sampler2D uTex;
uniform vec2 uDelta;
uniform float uThreshold;
out vec4 fragColor;
vec3 tap(vec2 uv){
  vec3 s=texture(uTex,uv).rgb;
  return s*smoothstep(uThreshold,uThreshold+0.22,max(s.r,max(s.g,s.b)));
}
void main(){
  vec2 k=uDelta;
  vec3 c=tap(vUv)*0.25;
  c+=(tap(vUv+k)+tap(vUv-k)+tap(vUv+k*vec2(1.0,-1.0))+tap(vUv+k*vec2(-1.0,1.0)))*0.1875;
  fragColor=vec4(c,1.0);
}`);
const progCompose=link(quadVS,`#version 300 es
precision highp float;
in vec2 vUv;
uniform sampler2D uBase,uA,uB,uC,uD;
uniform float uBloom,uExposure;
out vec4 fragColor;
void main(){
  vec3 s=texture(uBase,vUv).rgb;
  vec3 h=0.32*texture(uA,vUv).rgb+0.50*texture(uB,vUv).rgb+0.72*texture(uC,vUv).rgb+0.89*texture(uD,vUv).rgb;
  vec2 p=vUv*2.0-1.0;
  float vig=1.0-0.44*smoothstep(0.32,1.64,length(p));
  vec3 color=(s+uBloom*h*(1.0-s*0.95)/(1.0+h*0.52))*uExposure*vig;
  fragColor=vec4(color,1.0);
}`);

// --- Unit Cube Geometry (24 verts, 36 indices) ---
const cubeVerts=new Float32Array([
  // +X
  0.5,-0.5,-0.5, 1,0,0,  0.5,0.5,-0.5, 1,0,0,  0.5,0.5,0.5, 1,0,0,  0.5,-0.5,0.5, 1,0,0,
  // -X
 -0.5,-0.5, 0.5,-1,0,0, -0.5,0.5, 0.5,-1,0,0, -0.5,0.5,-0.5,-1,0,0, -0.5,-0.5,-0.5,-1,0,0,
  // +Y
 -0.5, 0.5,-0.5, 0,1,0, -0.5,0.5, 0.5, 0,1,0,  0.5,0.5, 0.5, 0,1,0,  0.5, 0.5,-0.5, 0,1,0,
  // -Y
 -0.5,-0.5, 0.5, 0,-1,0,-0.5,-0.5,-0.5,0,-1,0, 0.5,-0.5,-0.5,0,-1,0, 0.5,-0.5, 0.5, 0,-1,0,
  // +Z
 -0.5,-0.5, 0.5, 0,0,1,  0.5,-0.5, 0.5, 0,0,1,  0.5,0.5, 0.5, 0,0,1, -0.5, 0.5, 0.5, 0,0,1,
  // -Z
  0.5,-0.5,-0.5, 0,0,-1,-0.5,-0.5,-0.5, 0,0,-1,-0.5,0.5,-0.5, 0,0,-1, 0.5, 0.5,-0.5, 0,0,-1
]);
const cubeIdx=new Uint16Array([
  0,1,2, 0,2,3,  4,5,6, 4,6,7,  8,9,10, 8,10,11,
  12,13,14, 12,14,15,  16,17,18, 16,18,19,  20,21,22, 20,22,23
]);

function makeInstVao(maxInstances){
  const vao=gl.createVertexArray(); gl.bindVertexArray(vao);
  const vbo=gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER,vbo); gl.bufferData(gl.ARRAY_BUFFER,cubeVerts,gl.STATIC_DRAW);
  const ebo=gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ebo); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,cubeIdx,gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0,3,gl.FLOAT,false,24,0);
  gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1,3,gl.FLOAT,false,24,12);
  const ibo=gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER,ibo);
  gl.bufferData(gl.ARRAY_BUFFER,maxInstances*80,gl.DYNAMIC_DRAW);
  for(let k=0;k<5;k++){
    gl.enableVertexAttribArray(2+k);
    gl.vertexAttribPointer(2+k,4,gl.FLOAT,false,80,k*16);
    gl.vertexAttribDivisor(2+k,1);
  }
  gl.bindVertexArray(null);
  return {vao,ibo,buf:new Float32Array(maxInstances*20),count:0};
}

// --- Build Moonlit Shrine Stage + Mage Scale Avatar ---
const stageVao=makeInstVao(3200);
{
  let seed=309415;
  const rnd=()=>{seed=(Math.imul(1664525,seed)+1013904223)>>>0;return seed/4294967296;};
  const pick=a=>a[Math.floor(rnd()*a.length)];
  const tau=Math.PI*2;
  let n=0;
  const add=(x,y,z,w,h,d,hex,ry=0,unlit=0)=>{
    if(n>=3199)return;
    const c=hexToRgb(hex);
    writeEulerBox(stageVao.buf,n++,x,y,z,w,h,d,ry,c[0],c[1],c[2],unlit?0:1);
  };
  const tiles=['344058','353f54','313e52','324458','41495c','37405a'];
  const trims=['485265','465773','3f5162','47516c'], dark=['25334b','212d42','2b3651','28344c'];
  const green=['203c48','29545a','23484c','27424d'], gold='9e7550';
  add(0,-0.43,0,11.2,0.67,11.2,'131f34');
  for(let x=-5;x<=5;x++)for(let z=-5;z<=5;z++){
    const edge=Math.max(Math.abs(x),Math.abs(z));
    add(x,-0.125,z,0.992,0.204,0.992,'19243b');
    add(x,-0.051,z,0.967,0.095,0.967,pick(edge===5?dark:tiles));
    if(x<5&&z<5)add(x+0.5,0.007,z+0.5,0.06,0.023,0.06,edge===4?gold:'697189',Math.PI/4);
    if(edge===5&&rnd()<0.34)for(let i=0;i<5;i++)
      add(x+0.6*(rnd()-0.5),0.02,z+0.6*(rnd()-0.5),0.08,0.08+0.13*rnd(),0.08,pick(green));
  }
  const course=(r,w,h,cnt,hex,y=0.005)=>{
    for(let i=0;i<cnt;i++){
      const a=i*tau/cnt;
      add(Math.cos(a)*r,y,Math.sin(a)*r,w,h,(tau*r/cnt)*0.95,hex,-a);
    }
  };
  course(3.93,0.047,0.014,64,'8f7251');
  course(3.83,0.025,0.012,56,'897258');
  course(2.86,0.036,0.015,56,'655873');
  for(let i=0;i<24;i++){
    const a=i*tau/24;
    add(3.66*Math.cos(a),0.008,3.66*Math.sin(a),i%3===0?0.24:0.10,0.018,0.06,gold,-a);
  }
  const col=(x,z,h,lit)=>{
    for(let i=0;i<3;i++)add(x,i*0.154+0.078,z,1.04-0.11*i,0.15,1.04-0.11*i,pick(trims));
    const steps=Math.max(1,Math.round(h/0.34));
    for(let i=0;i<steps;i++)add(x,0.47+h*(i+0.5)/steps,z,0.62,h/steps-0.014,0.62,pick(dark));
    for(let i=0;i<3;i++)add(x,h+0.51+i*0.086,z,0.75+0.095*i,0.085,0.75+0.095*i,i===1?gold:pick(trims));
    if(lit){
      const y=h+0.80;
      add(x,y,z,0.62,0.10,0.62,'18263d');
      add(x,y+0.23,z,0.34,0.36,0.34,'5ed9ee',0,1);
      for(let i=0;i<4;i++)add(x,y+0.46+i*0.088,z,0.72-i*0.16,0.088,0.72-i*0.16,pick(dark));
      add(x,y+0.84,z,0.10,0.10,0.10,gold);
    }
  };
  for(const s of [-1,1]){
    for(let i=-3;i<=3;i++){
      const h=0.24+(Math.abs(i)===3?0.23:0);
      add(s*5.32,h*0.5,i,0.38,h,0.954,pick(dark)); add(s*5.32,h,i,0.41,0.079,0.982,pick(trims));
      add(i,h*0.5,-5.32,0.954,h,0.38,pick(dark)); add(i,h,-5.32,0.982,0.079,0.41,pick(trims));
    }
    col(s*4.72,-4.72,1.81,true); col(s*4.92,3.56,0.39,true); col(s*2.99,-5.2,0.72,true); col(s*4.4,5.05,0.25,false);
  }
  // 3-head-tall Voxel Mage scale reference at caster (-2, 0, 3), facing origin
  const cx=-2.0, cz=3.0, cyaw=Math.atan2(2.0,-3.0);
  add(cx,0.18,cz,0.28,0.36,0.22,'2c3650',cyaw);
  add(cx,0.58,cz,0.34,0.46,0.24,'dce4f2',cyaw);
  add(cx,0.58,cz,0.36,0.08,0.26,'caa252',cyaw);
  add(cx,1.06,cz,0.36,0.36,0.34,'e8eef7',cyaw);
  // Staff + glowing crystal at tip (-1.64, 1.56, 2.84)
  add(-1.68,0.82,2.86,0.06,1.38,0.06,'5a402c',cyaw);
  add(-1.64,1.56,2.84,0.13,0.15,0.13,'7ce4ff',0,1);
  stageVao.count=n;
  gl.bindBuffer(gl.ARRAY_BUFFER,stageVao.ibo);
  gl.bufferSubData(gl.ARRAY_BUFFER,0,stageVao.buf.subarray(0,n*20));
}

const spellVao=makeInstVao(3200);
const emptyVao=gl.createVertexArray();

// --- Render Targets for 4-Stage Bloom ---
function makeRt(withDepth){
  const fb=gl.createFramebuffer(), tex=gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D,tex);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
  gl.bindFramebuffer(gl.FRAMEBUFFER,fb);
  gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,tex,0);
  let rb=null;
  if(withDepth){
    rb=gl.createRenderbuffer();
    gl.bindRenderbuffer(gl.RENDERBUFFER,rb);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER,gl.DEPTH_ATTACHMENT,gl.RENDERBUFFER,rb);
  }
  gl.bindFramebuffer(gl.FRAMEBUFFER,null);
  return {fb,tex,rb,w:4,h:4};
}
const rtBase=makeRt(true), rtA=makeRt(false), rtB=makeRt(false), rtC=makeRt(false), rtD=makeRt(false);
const rts=[rtBase,rtA,rtB,rtC,rtD];
function resizeRt(rt,w,h){
  rt.w=Math.max(2,w); rt.h=Math.max(2,h);
  gl.bindTexture(gl.TEXTURE_2D,rt.tex);
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA8,rt.w,rt.h,0,gl.RGBA,gl.UNSIGNED_BYTE,null);
  if(rt.rb){
    gl.bindRenderbuffer(gl.RENDERBUFFER,rt.rb);
    gl.renderbufferStorage(gl.RENDERBUFFER,gl.DEPTH_COMPONENT24,rt.w,rt.h);
  }
}

// --- Camera & State ---
let camYaw=0.4636, camPitch=0.545, camZoom=1.0;
const camTarget=[0,1.15,0];
let playing=true, repeat=true, glow=true, reduce=false, showRange=true, lightsOn=true;
let speed=1, t=0, index=DEFAULT_INDEX, frames=null, dirty=true;
let vpW=1280, vpH=720;

function home(){camYaw=0.4636;camPitch=0.545;camZoom=1.0;dirty=true;}
function resize(){
  const w=innerWidth, h=innerHeight;
  const dpr=Math.min(1.75,window.devicePixelRatio||1,Math.sqrt(2400000/Math.max(1,w*h)));
  vpW=Math.max(4,Math.floor(w*dpr)); vpH=Math.max(4,Math.floor(h*dpr));
  canvas.width=vpW; canvas.height=vpH;
  let fac=1;
  for(const rt of rts){resizeRt(rt,Math.ceil(vpW/fac),Math.ceil(vpH/fac));fac*=2;}
  dirty=true;
}
resize(); addEventListener('resize',resize);

// Pointer orbit + wheel zoom
let drag=null;
canvas.addEventListener('pointerdown',e=>{drag={x:e.clientX,y:e.clientY,id:e.pointerId};canvas.setPointerCapture(e.pointerId);});
canvas.addEventListener('pointermove',e=>{
  if(!drag||drag.id!==e.pointerId)return;
  camYaw-=(e.clientX-drag.x)*0.007;
  camPitch=clamp(camPitch+(e.clientY-drag.y)*0.006,0.13,1.48);
  drag.x=e.clientX; drag.y=e.clientY; dirty=true;
});
canvas.addEventListener('pointerup',e=>{if(drag&&drag.id===e.pointerId)drag=null;});
canvas.addEventListener('wheel',e=>{e.preventDefault();camZoom=clamp(camZoom*(e.deltaY>0?0.91:1.10),0.5,3.5);dirty=true;},{passive:false});

// Uniform locations
const uB={
  vp:gl.getUniformLocation(progBox,'uVP'),
  cam:gl.getUniformLocation(progBox,'uCamPos'),
  sPos:gl.getUniformLocation(progBox,'uSpellPos'),
  sCol:gl.getUniformLocation(progBox,'uSpellCol'),
  sPow:gl.getUniformLocation(progBox,'uSpellPow'),
  wPos:gl.getUniformLocation(progBox,'uWandPos'),
  wCol:gl.getUniformLocation(progBox,'uWandCol'),
  wPow:gl.getUniformLocation(progBox,'uWandPow'),
  lOn:gl.getUniformLocation(progBox,'uLightsOn'),
};
const uD={
  tex:gl.getUniformLocation(progDown,'uTex'),
  delta:gl.getUniformLocation(progDown,'uDelta'),
  thr:gl.getUniformLocation(progDown,'uThreshold'),
};
const uC={
  base:gl.getUniformLocation(progCompose,'uBase'),
  a:gl.getUniformLocation(progCompose,'uA'),
  b:gl.getUniformLocation(progCompose,'uB'),
  c:gl.getUniformLocation(progCompose,'uC'),
  d:gl.getUniformLocation(progCompose,'uD'),
  bloom:gl.getUniformLocation(progCompose,'uBloom'),
  exp:gl.getUniformLocation(progCompose,'uExposure'),
};

const palCache=SPELLS.map(s=>({
  pal:s.palette.map(hexToRgb),
  light:hexToRgb(s.light),
  lastHit:Math.max(...s.hits.map(h=>h[0]))
}));

function render(sec){
  if(!frames)return;
  const sp=SPELLS[index], pc=palCache[index];
  const sampleIdx=clamp(Math.round(sec*48),0,144);
  const data=frames[index][sampleIdx];
  const arr=data.v, i8=data.u;
  const usedBins=new Uint8Array(8);
  let outN=0;

  for(let n=0;n<data.count;n++){
    const j=n*8, o=n*16, bin=i8[o+15]&7;
    usedBins[bin]=1;
    const rgb=pc.pal[bin];
    writeAxisBox(
      spellVao.buf, outN++,
      arr[j]/70, arr[j+1]/70, arr[j+2]/70,
      (arr[j+3]&0xffff)/70, (arr[j+4]&0xffff)/70, (arr[j+5]&0xffff)/70,
      i8[o+12], i8[o+13], i8[o+14],
      rgb[0], rgb[1], rgb[2], bin>=5?1:0
    );
  }

  // SRPG AoE tile footprint markers + active dynamic PointLight target
  const f=sec*24;
  let lightPeak=0, who=sp.hits[0];
  for(const h of sp.hits){
    const delta=f-h[0];
    if(delta>=0){
      const pk=Math.exp(-0.18*delta);
      if(pk>=lightPeak){lightPeak=pk; who=h;}
    }
    if(!showRange)continue;
    const hot=(delta>=0&&delta<4);
    const col=hot?pc.pal[0]:pc.light;
    const mul=delta<0?0.55:(0.35+Math.exp(-0.18*delta)*0.65);
    const rr=col[0]*mul, gg=col[1]*mul, bb=col[2]*mul;
    for(const side of [-1,1]){
      if(outN+2>3200)break;
      writeEulerBox(spellVao.buf,outN++,h[1],0.025,h[2]+side*0.435,0.89,0.015,0.032,0,rr,gg,bb,0);
      writeEulerBox(spellVao.buf,outN++,h[1]+side*0.435,0.025,h[2],0.032,0.015,0.89,0,rr,gg,bb,0);
    }
  }
  spellVao.count=outN;
  if(outN>0){
    gl.bindBuffer(gl.ARRAY_BUFFER,spellVao.ibo);
    gl.bufferSubData(gl.ARRAY_BUFFER,0,spellVao.buf.subarray(0,outN*20));
  }

  // Compute camera VP
  const dist=22.0;
  const eye=[
    camTarget[0]+dist*Math.cos(camPitch)*Math.sin(camYaw),
    camTarget[1]+dist*Math.sin(camPitch),
    camTarget[2]+dist*Math.cos(camPitch)*Math.cos(camYaw)
  ];
  const aspect=vpW/Math.max(1,vpH);
  const scale=Math.max(8.6,9.5/aspect)/camZoom;
  const P=mat4Ortho(-scale*aspect/2,scale*aspect/2,-scale/2,scale/2,0.1,95.0);
  const V=mat4LookAt(eye,camTarget);
  const VP=mat4Mul(new Float32Array(16),P,V);

  // Dynamic lights matching spell impact + caster wand
  const fade=smoothstep(3,25,f)*(1-smoothstep(45,66,f));
  const endFade=clamp((72-f)/8,0,1);
  const sPow=((reduce?0.9:2.4)*fade+lightPeak*(reduce?0.6:3.2))*endFade;
  const wPow=(reduce?0.5:1.5)*smoothstep(2,18,f)*(1-smoothstep(26,41,f));
  const sPos=[
    (index===1||index===2)?who[1]:0,
    1.85,
    (index===2)?who[2]:0
  ];

  // Pass 1: Scene -> rtBase
  gl.bindFramebuffer(gl.FRAMEBUFFER,rtBase.fb);
  gl.viewport(0,0,rtBase.w,rtBase.h);
  gl.enable(gl.DEPTH_TEST);
  gl.clearColor(0.043,0.082,0.153,1.0);
  gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);

  gl.useProgram(progBox);
  gl.uniformMatrix4fv(uB.vp,false,VP);
  gl.uniform3fv(uB.cam,eye);
  gl.uniform3fv(uB.sPos,sPos);
  gl.uniform3fv(uB.sCol,pc.light);
  gl.uniform1f(uB.sPow,sPow);
  gl.uniform3f(uB.wPos,-1.64,1.56,2.84);
  gl.uniform3fv(uB.wCol,pc.light);
  gl.uniform1f(uB.wPow,wPow);
  gl.uniform1f(uB.lOn,lightsOn?1.0:0.0);

  gl.bindVertexArray(stageVao.vao);
  gl.drawElementsInstanced(gl.TRIANGLES,36,gl.UNSIGNED_SHORT,0,stageVao.count);
  if(spellVao.count>0){
    gl.bindVertexArray(spellVao.vao);
    gl.drawElementsInstanced(gl.TRIANGLES,36,gl.UNSIGNED_SHORT,0,spellVao.count);
  }

  // Pass 2: 4-Stage Downsample Bloom
  gl.disable(gl.DEPTH_TEST);
  gl.bindVertexArray(emptyVao);
  if(glow){
    gl.useProgram(progDown);
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform1i(uD.tex,0);
    let src=rtBase;
    const chain=[rtA,rtB,rtC,rtD];
    for(let i=0;i<chain.length;i++){
      const dst=chain[i];
      gl.bindFramebuffer(gl.FRAMEBUFFER,dst.fb);
      gl.viewport(0,0,dst.w,dst.h);
      gl.bindTexture(gl.TEXTURE_2D,src.tex);
      const step=i?1.47:0.68;
      gl.uniform2f(uD.delta,step/src.w,step/src.h);
      gl.uniform1f(uD.thr,i?-0.25:0.28);
      gl.drawArrays(gl.TRIANGLES,0,3);
      src=dst;
    }
  }

  // Pass 3: Compose -> Screen
  gl.bindFramebuffer(gl.FRAMEBUFFER,null);
  gl.viewport(0,0,vpW,vpH);
  gl.useProgram(progCompose);
  const texs=[rtBase.tex,rtA.tex,rtB.tex,rtC.tex,rtD.tex];
  const locs=[uC.base,uC.a,uC.b,uC.c,uC.d];
  for(let i=0;i<5;i++){
    gl.activeTexture(gl.TEXTURE0+i);
    gl.bindTexture(gl.TEXTURE_2D,texs[i]);
    gl.uniform1i(locs[i],i);
  }
  gl.uniform1f(uC.bloom,glow?(reduce?0.20:(sp.bloom||0.85)):0.0);
  gl.uniform1f(uC.exp,reduce?0.80:1.02);
  gl.drawArrays(gl.TRIANGLES,0,3);

  let draws=0; for(let i=0;i<8;i++)draws+=usedBins[i];
  $('seek').value=Math.round(f*4);
  $('frame').textContent=sec.toFixed(2)+' s / f'+f.toFixed(1);
  const ph=f<27?'詠唱':f<28.25?'解放':f<pc.lastHit+5?'着弾':f<pc.lastHit+22?'展開':'残光';
  $('stats').textContent=`${ph}  /  ${data.count.toLocaleString('en-US')} vox  ·  ${draws} 色  ·  光源:${lightsOn?'ON':'OFF'}`;
  dirty=false;
}

function play(){if(t>=3)t=0;playing=true;$('play').textContent='Ⅱ';}
function pause(){playing=false;$('play').textContent='▶';}
function seek(sec){pause();t=clamp(Number(sec),0,3);render(t);}
function selectSpell(i){
  index=clamp(Number(i)|0,0,SPELLS.length-1);
  const s=SPELLS[index];
  document.documentElement.style.setProperty('--glint','#'+s.light);
  $('num').textContent='0'+(index+1);
  $('title').textContent=s.name;
  $('en').textContent=s.en+'  ·  '+s.shape;
  document.querySelectorAll('.tab').forEach((b,j)=>b.setAttribute('aria-pressed',String(j===index)));
  $('ticks').innerHTML=Array.from(new Set(s.hits.map(h=>h[0]))).map(h=>'<i style="left:'+(100*h/72)+'%"></i>').join('');
  t=0; render(t); play();
}

$('tabs').innerHTML=SPELLS.map((s,i)=>
  `<button class="tab" data-spell="${i}"><svg viewBox="0 0 40 40" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="${ICONS[i]||ICONS[4]}"/></svg><div><span class="spell">${s.name}</span><small>${s.shape}</small></div></button>`
).join('');
document.querySelectorAll('.tab').forEach((b,i)=>b.onclick=()=>selectSpell(i));
$('home').onclick=home;
$('seek').oninput=e=>seek(+e.target.value/96);
$('replay').onclick=()=>{t=0;play();};
$('play').onclick=()=>playing?pause():play();
$('speed').onclick=()=>{speed=({1:0.5,0.5:0.25,0.25:1})[speed];$('speed').textContent=speed+'×';};
const bindToggle=(id,fn)=>{$(id).onclick=()=>{$(id).setAttribute('aria-pressed',String(fn()));dirty=true;if(!playing)render(t);};};
bindToggle('repeat',()=>repeat=!repeat);
bindToggle('range',()=>showRange=!showRange);
bindToggle('glow',()=>glow=!glow);
bindToggle('reduce',()=>reduce=!reduce);
bindToggle('lights',()=>lightsOn=!lightsOn);

addEventListener('keydown',e=>{
  if(e.target.tagName==='INPUT')return;
  if(e.code==='Space'){e.preventDefault();playing?pause():play();}
  if(e.code==='KeyR')$('replay').click();
  if(e.code==='KeyL')$('lights').click();
  if(e.code==='KeyT')$('range').click();
  if(e.code==='KeyG')$('glow').click();
  if(e.code==='KeyH')$('app').hidden=!$('app').hidden;
  if(e.code==='Escape')$('app').hidden=false;
  if(e.code==='ArrowLeft'||e.code==='ArrowRight'){e.preventDefault();seek(t+(e.code==='ArrowLeft'?-1:1)/48);}
  if(/^[1-5]$/.test(e.key))selectSpell(+e.key-1);
});

let last=0;
function loop(now){
  const dt=last?Math.min((now-last)/1000,0.08):0; last=now;
  if(playing){
    t+=speed*dt;
    if(t>=3){if(repeat)t%=3;else{t=3;pause();}}
  }
  if(playing||dirty)render(t);
  requestAnimationFrame(loop);
}

async function init(){
  const bin=Uint8Array.from(atob(BAKED),c=>c.charCodeAt(0));
  const buf=await new Response(new Blob([bin]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
  const dv=new DataView(buf);
  let cursor=0; frames=[];
  for(let i=0;i<SPELLS.length;i++){
    const fs=[];
    for(let j=0;j<=144;j++){
      const count=dv.getUint16(cursor,true); cursor+=2;
      const v=new Int16Array(buf,cursor,count*8);
      const u=new Int8Array(buf,cursor,count*16);
      fs.push({count,v,u}); cursor+=count*16;
    }
    frames.push(fs);
  }
  if(cursor!==buf.byteLength)throw new Error('Damaged baked stream');
  window.spellLab={list:SPELLS,seek,selectSpell,pause,play,home};

  // Optional query params (?spell=holycross&frame=38&pause=1&ui=1)
  const q=new URLSearchParams(location.search);
  let startIdx=DEFAULT_INDEX;
  if(q.has('spell')){
    const sv=q.get('spell').toLowerCase();
    const byId=SPELLS.findIndex(s=>s.id===sv||s.en.toLowerCase()===sv);
    if(byId>=0)startIdx=byId;
    else if(!Number.isNaN(+sv))startIdx=clamp(+sv,0,SPELLS.length-1);
  }
  if(q.get('ui')==='0')$('app').hidden=true;
  if(q.get('lights')==='0'){$('lights').setAttribute('aria-pressed','false');lightsOn=false;}
  selectSpell(startIdx);
  if(q.has('frame')){seek(Number(q.get('frame'))/24);}
  else if(q.get('pause')==='1'){pause();}
  $('loading').hidden=true;
  document.body.dataset.ready='true';
  requestAnimationFrame(loop);
}
init().catch(err=>{$('loading').textContent='読み込み失敗: '+err.message;console.error(err);});
})();
</script>
</body>
</html>
"""


def build_html(out_html: Path, default_index: int = 4) -> dict:
    meta, raw = bake_all_spells()
    packed = base64.b64encode(gzip.compress(raw, compresslevel=9, mtime=0)).decode("ascii")
    html = (
        HTML_TEMPLATE.replace("__SPELLS__", json.dumps(meta, ensure_ascii=False))
        .replace("__BAKED__", packed)
        .replace("__DEFAULT_INDEX__", str(default_index))
    )
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")
    return {
        "out_html": str(out_html),
        "html_bytes": out_html.stat().st_size,
        "raw_stream_bytes": len(raw),
        "spells": [
            {
                "id": m["id"],
                "name": m["name"],
                "tiles": len(m["hits"]),
                "peak_cubes": m["peakCubes"],
                "peak_buckets": m["peakBuckets"],
            }
            for m in meta
        ],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build standalone WebGL2 grand spell HTML preview")
    ap.add_argument(
        "--out",
        default="outputs/grand_spells_preview/grand_spells_preview.html",
        help="出力 HTML パス",
    )
    ap.add_argument(
        "--default-spell",
        type=int,
        default=4,
        help="初期選択する術インデックス (0=Phoenix..4=HolyCross)",
    )
    args = ap.parse_args(argv)
    res = build_html(Path(args.out), default_index=args.default_spell)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
