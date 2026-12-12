const fs=require('node:fs'), esbuild=require('esbuild'),zlib=require('node:zlib')
const files={}
for(const f of fs.readdirSync('models').filter(s=>s.endsWith('.glb')&&s!=='blocking.glb')){
 files[f.slice(0,-4)]=zlib.gzipSync(fs.readFileSync('models/'+f)).toString('base64')
}
const code=esbuild.buildSync({entryPoints:['player.js'],bundle:true,minify:true,write:false,legalComments:'inline',nodePaths:(process.env.NODE_PATH||'').split(require('path').delimiter).filter(Boolean)}).outputFiles[0].text
const html=fs.readFileSync('viewer.template.html','utf8').replace('__ASSETS__',()=>JSON.stringify(files)).replace('__BUNDLE__',()=>code)
fs.writeFileSync('viewer.html',html)
