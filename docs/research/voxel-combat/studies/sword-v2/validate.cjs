const fs=require('node:fs'), validator=require('gltf-validator')
;(async()=>{
 const reports={}
 for(const folder of ['models','props'])for(const f of fs.readdirSync(folder).filter(s=>s.endsWith('.glb'))){
    const file=folder+'/'+f
    const r=await validator.validateBytes(new Uint8Array(fs.readFileSync(file)),{uri:file,writeTimestamp:false})
    reports[file]=r.issues
    console.log(file,r.issues.numErrors,r.issues.numWarnings)
    if(r.issues.numErrors+r.issues.numWarnings)process.exitCode=1
 }
 fs.writeFileSync('reviews/khronos.json',JSON.stringify(reports,null,2))
})()
