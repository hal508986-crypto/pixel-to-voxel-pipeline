const {chromium}=require('playwright-core')
const fs=require('node:fs')
const {pathToFileURL}=require('node:url')
;(async()=>{
 const browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL||'chrome',headless:true})
 try{
 const page=await browser.newPage({offline:true})
 await page.goto(pathToFileURL(require('node:path').resolve('player.js')).href)
 const result=await page.evaluate(async()=>{
   const rows=[]
   document.body.replaceChildren()
   for(const name of ['showcase','slow']){
     const v=document.createElement('video')
     v.muted=true;v.src=name+'.mp4';v.width=480;document.body.append(v)
     await v.play();await new Promise((ok,err)=>{v.onended=ok;v.onerror=err})
     const q=v.getVideoPlaybackQuality()
     rows.push({name,duration:v.duration,frames:q.totalVideoFrames,dropped:q.droppedVideoFrames});v.remove()
   }
   return rows
 })
 fs.writeFileSync('reviews/single.json',JSON.stringify(result));console.log(result)
 }finally{await browser.close()}
})()
