const fs=require('node:fs'), validator=require('gltf-validator')
;(async()=>{
 const reports={}
 for(const file of fs.readdirSync('models').filter(s=>s.endsWith('.glb'))){
    const r=await validator.validateBytes(new Uint8Array(fs.readFileSync('models/'+file)),{uri:file,writeTimestamp:false})
    reports[file]=r.issues
    console.log(file,r.issues.numErrors,r.issues.numWarnings)
    if(r.issues.numErrors+r.issues.numWarnings)process.exitCode=1
 }
 fs.writeFileSync('reviews/khronos.json',JSON.stringify(reports,null,2))
})()
