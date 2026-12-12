const {chromium}=require('playwright-core')
const {pathToFileURL}=require('node:url')
const fs=require('node:fs')
;(async()=>{
 const browser=await chromium.launch({channel:process.env.BROWSER_CHANNEL||'chrome',headless:true})
 try{
 const page=await browser.newPage({offline:true})
 await page.goto(pathToFileURL(require('node:path').resolve('player.js')).href)
 const data=await page.evaluate(async tags=>{
    document.body.innerHTML=''
    return Promise.all(tags.map(async tag=>{
      const v=document.createElement('video')
      v.src=tag+'.mp4';v.muted=true;v.width=305
      document.body.append(v)
      const start=performance.now()
      await v.play()
      await new Promise((ok,err)=>{v.onended=ok;v.onerror=err})
      const quality=v.getVideoPlaybackQuality()
      return {tag,rate:v.playbackRate,duration:v.duration,wall:(performance.now()-start)/1000,frames:quality.totalVideoFrames,dropped:quality.droppedVideoFrames}
    }))
 },['reviews/R1','reviews/R2','reviews/R3','reviews/R4','showcase','reviews/slow','reviews/controlled_1','reviews/controlled_4','reviews/timing_1','reviews/timing_4'])
 console.log(data)
 fs.writeFileSync('reviews/playback.json',JSON.stringify(data,null,2))
 }finally{await browser.close()}
})()
