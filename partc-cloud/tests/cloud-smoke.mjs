// The demo dataset has a fixed size. Never replay a completed browser submission.
import { chromium, webkit, expect } from '../web/node_modules/@playwright/test/index.mjs'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import {randomUUID} from 'node:crypto'
const url = process.env.SURVEY_TEST_ORIGIN
assert(url?.startsWith('https://'), 'Provide a disposable test origin via SURVEY_TEST_ORIGIN')
fs.mkdirSync('evidence', {recursive:true})
fs.mkdirSync('.local', {recursive:true, mode:0o700})
const api = url + '/api/v1/responses'
const path = 'evidence/cloud-receipts.json'
const results = fs.existsSync(path) ? JSON.parse(fs.readFileSync(path)) : []
const ratings = ['Good','OK','Poor','Good','OK','Good']
for (let i=0;i<2;i++) {
  if (results[i]) continue
  const browser = await (i ? webkit : chromium).launch()
  const view = i ? 'mobile' : 'desktop'
  try {
    const page = await browser.newPage({ viewport: i ? {width:390,height:844} : {width:1440,height:900},
      reducedMotion:'reduce',timezoneId:'Asia/Kuala_Lumpur', isMobile:!!i, hasTouch:!!i })
    assert.equal((await page.goto(url)).status(),200)
    await page.getByRole('link',{name:'Start survey'}).waitFor()
    await page.screenshot({path:'evidence/'+view+'-home.png',fullPage:true})
    await page.getByRole('link',{name:'Start survey'}).click()
    await page.getByLabel(ratings[i],{exact:true}).check()
    await page.screenshot({path:'evidence/'+view+'-survey.png',fullPage:true})
    const [r]=await Promise.all([page.waitForResponse(api),page.getByRole('button',{name:'Submit rating'}).click()])
    const receipt=await r.json()
    assert.equal(r.status(),201)
    assert.equal(receipt.rating,ratings[i])
    results.push({view,status:r.status(),request_id:r.headers()['x-request-id'],receipt})
    fs.writeFileSync(path,JSON.stringify(results,null,2))
    await expect(page.locator('.receipt-id strong')).toHaveText(receipt.response_id)
    await page.screenshot({path:'evidence/'+view+'-receipt.png',fullPage:true})
  } finally {await browser.close()}
}
const keyFile='.local/replay-keys.json'
if(!fs.existsSync(keyFile))fs.writeFileSync(keyFile,JSON.stringify(ratings.map(()=>randomUUID())),{mode:0o600})
const keys=JSON.parse(fs.readFileSync(keyFile))
async function post(rating,submission_key){
  const res=await fetch(api,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({rating,submission_key})})
  const receipt=await res.json()
  return {status:res.status,request_id:res.headers.get('x-request-id'),receipt}
}
const invalid=await post('Gd',randomUUID())
assert.equal(invalid.status,422)
assert.equal(invalid.receipt.error.code,'invalid_rating')
const race=await Promise.all(Array.from({length:4},()=>post(ratings[2],keys[2])))
assert.equal(new Set(race.map(r=>r.receipt.response_id)).size,1)
assert.deepEqual(race.map(r=>r.status).sort(),results.length>2?[200,200,200,200]:[200,200,200,201])
if(!results[2]) results.push(race.find(r=>r.status===201))
fs.writeFileSync(path,JSON.stringify(results,null,2))
for(let i=results.length;i<6;i++){
  const r=await post(ratings[i],keys[i])
  assert.equal(r.status,201)
  results.push(r)
  fs.writeFileSync(path,JSON.stringify(results,null,2))
}
assert.deepEqual(results.map(x=>x.receipt.rating),ratings)
assert.equal(new Set(results.map(x=>x.receipt.response_id)).size,6)
const conflict=await post('Good',keys[2])
assert.equal(conflict.status,409)
const blocked=await fetch(url+'/api/v1/admin/overview')
assert.equal(blocked.status,404)
const checks={invalid,conflict,race,staffApiOnPublicHost:blocked.status}
const checksFile='evidence/http-controls.json'
if(!fs.existsSync(checksFile))fs.writeFileSync(checksFile,JSON.stringify(checks,null,2))
console.log('Six unique rows, browser receipts, replay, conflict, invalid input and route isolation verified.')
