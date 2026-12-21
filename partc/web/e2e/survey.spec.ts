import { test, expect, type Page } from '@playwright/test'
import { AxeBuilder } from '@axe-core/playwright'
import { createHash, randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'

const api = '/api/v1/responses'
const key = process.env.TEST_STAFF_KEY!
const button = (p: Page, name: string | RegExp) => p.getByRole('button', { name, exact: typeof name === 'string' })
async function staff(p: Page) {
  await p.goto('/admin')
  await p.getByLabel('Access key').fill(key)
  await button(p, 'Unlock').click()
  await expect(p.getByRole('heading',{name:'Customer satisfaction'})).toBeVisible()
}
async function axe(p: Page) {
  const results = await new AxeBuilder({page:p}).withTags(['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']).analyze()
  expect(results.violations.map(v => [v.id,v.nodes.map(n => n.target)])).toEqual([])
}

test('Home technology bar and project overview work without starting a survey', async ({page}) => {
  await page.goto('/')
  const tech = page.getByRole('list', { name: 'Project technologies' })
  await expect(tech.locator('strong')).toHaveText(['FastAPI', 'SQLite', 'XMDrive', 'PySpark'])
  const trigger = button(page, 'Project overview')
  const panel = page.getByRole('dialog', { name: 'Project overview' })
  await trigger.focus()
  await page.keyboard.press('Enter')
  await expect(panel).toBeVisible()
  await expect(panel.getByText('Proposed Google Cloud deployment')).toBeVisible()
  await axe(page)
  await page.keyboard.press('Escape')
  await expect(trigger).toBeFocused()
  await trigger.click()
  await button(page, 'Close overview').click()
  await expect(panel).toBeHidden()
  await expect(page).toHaveURL('/')
})

test('T05 T26 T28 keyboard submission, receipt, refresh, new survey and double-click', async ({page,browserName}) => {
  let posts = 0
  await page.route(api, async route => {posts++; await new Promise(r=>setTimeout(r,300)); await route.continue()})
  await page.goto('/')
  expect(await page.locator('html').getAttribute('lang')).toBe('en')
  await axe(page)
  await page.getByRole('link',{name:'Start survey'}).click()
  const submit = button(page,'Submit rating')
  await expect(submit).toBeDisabled()
  await expect(page.getByRole('radio',{checked:true})).toHaveCount(0)
  await axe(page)
  // macOS WebKit uses Option+Tab for full keyboard navigation by default.
  const tab = browserName === 'webkit' && process.platform === 'darwin' ? 'Alt+Tab' : 'Tab'
  await page.keyboard.press(tab)
  await expect(page.getByLabel('Good',{exact:true})).toBeFocused()
  await page.keyboard.press('Space')
  await page.keyboard.press('ArrowRight')
  await expect(page.getByLabel('OK',{exact:true})).toBeChecked()
  await page.keyboard.press(tab)
  await expect(submit).toBeFocused()
  await page.keyboard.press('Enter')
  await page.keyboard.press('Enter')
  const id = page.locator('.receipt-id strong')
  await expect(id).toHaveText(/^R-[0-9A-F]{16}$/)
  const saved = await id.innerText()
  await expect(page.locator('.receipt-rating strong')).toHaveText('OK')
  await expect(page.getByText('SWE309', {exact: false})).toBeVisible()
  await axe(page)
  await page.reload()
  await expect(id).toHaveText(saved)
  await page.goBack()
  await page.getByRole('link',{name:'Start survey'}).click()
  await page.getByLabel('Poor',{exact:true}).check()
  await submit.dblclick()
  await expect(id).toHaveText(/^R-/)
  await expect(id).not.toHaveText(saved)
  await expect(page.locator('.receipt-rating strong')).toHaveText('Poor')
  await page.getByRole('link', {name:'Back to home'}).click()
  await page.getByRole('link', {name:'Start survey'}).click()
  await expect(submit).toBeDisabled()
  await expect(page.getByRole('radio',{checked:true})).toHaveCount(0)
  expect(posts).toBe(2)
})

test('T06 T29 drop the real reply, reload, retry the same key, clipboard denied', async ({page}) => {
  const requests: string[] = []
  let firstID = ''
  await page.addInitScript(() => Object.defineProperty(navigator,'clipboard',{value:undefined}))
  await page.route(api, async route => {
    requests.push(route.request().postData()!)
    const res = await route.fetch()
    if (requests.length === 1) {
      expect(res.status()).toBe(201)
      firstID = (await res.json()).response_id
      await route.abort()
    } else {
      expect(res.status()).toBe(200)
      await route.fulfill({response:res})
    }
  })
  await page.goto('/survey')
  await page.getByLabel('Good',{exact:true}).check()
  await button(page,'Submit rating').click()
  await expect(button(page,'Try again')).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('OK',{exact:true})).toBeDisabled()
  await button(page,'Try again').click()
  await expect(page.locator('.receipt-id strong')).toHaveText(firstID)
  expect(requests).toEqual([requests[0],requests[0]])
  await button(page,'Copy ID').click()
  await expect(page.getByText('Select the ID to copy it.')).toBeVisible()
})

test('T07 T29 server validation, key conflict, explicit recovery, no auto-submit', async ({page}) => {
  let n = 0
  await page.route(api, route => {
    n++
    return route.fulfill({status:n===1?422:409,json:{error:{code:n===1?'invalid_rating':'key_conflict'}}})
  })
  await page.goto('/survey')
  for (const rating of ['Good','Poor']) {
    await page.getByLabel(rating,{exact:true}).check()
    await button(page,'Submit rating').click()
    if (n < 2 && rating === 'Good') await expect(page.getByText('Choose Good, OK or Poor.')).toBeVisible()
  }
  await button(page,'Start a new survey').click()
  await button(page,'Confirm').click()
  await expect(button(page,'Submit rating')).toBeDisabled()
  expect(n).toBe(2)
})

test('T29 blocked browser storage prevents sending', async ({page}) => {
  let sent = false
  await page.addInitScript(() => Object.defineProperty(window,'sessionStorage',{get(){throw new Error('blocked')}}))
  page.on('request', r=>{ if (r.method()==='POST') sent=true })
  await page.goto('/survey')
  await expect(page.getByText('Allow site storage to submit your rating.')).toBeVisible()
  expect(sent).toBe(false)
})

test('T12 T13 T16 T17 staff listing, export locked snapshot, lookup and lock', async ({page,request}) => {
  async function insert() {
    const response = await request.post(api,{data:{rating:'OK',submission_key:randomUUID()}})
    expect(response.status()).toBe(201)
    return (await response.json()).response_id
  }
  const id = await insert()
  for (let i=0;i<5;i++) await insert()
  await staff(page)
  await axe(page)
  await expect(page.locator('.staff-stat')).toHaveCount(4)
  await page.setViewportSize({width:1280,height:720})
  await expect(page.locator('.staff-list tbody tr')).toHaveCount(4)
  expect(await page.locator('.staff-pagination').evaluate(el=>el.getBoundingClientRect().bottom)).toBeLessThanOrEqual(720)
  const ok = page.locator('.staff-stat[data-tone="OK"]')
  const oldOK = Number(await ok.locator('strong').innerText())
  const count = Number(await page.locator('.staff-stat strong').first().innerText())
  await insert()
  await button(page,'Next').click()
  await expect(button(page,'Previous')).toBeVisible()
  const search = page.getByLabel('Find by response ID')
  await search.fill(id)
  await search.press('Enter')
  await expect(page.getByRole('dialog')).toContainText(id)
  await expect(page.locator('.staff-drawer .staff-rating strong')).toHaveText('OK')
  await expect(button(page,'Copy ID')).toBeVisible()
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:{
    writeText: async (text:string) => { if (!document.querySelector('.staff-drawer')?.textContent?.includes(text)) throw Error() }
  }}))
  await button(page,'Copy ID').press('Enter')
  await expect(page.getByRole('dialog')).toContainText('Copied')
  await page.keyboard.press('Escape')
  await expect(search).toBeFocused()
  await search.fill('R-0000000000000000')
  await search.press('Enter')
  await expect(page.getByText('No response found.')).toBeVisible()
  async function save(name:string) {
    const [download] = await Promise.all([page.waitForEvent('download'),button(page,name).click()])
    return readFile(await download.path())
  }
  const csv = await save('Export CSV')
  await expect(page.getByText('CSV verified')).toBeVisible()
  await axe(page)
  const meta = JSON.parse((await save('Save verification file')).toString())
  expect(meta.sha256).toBe(createHash('sha256').update(csv).digest('hex'))
  expect(csv.toString().trim().split('\n')).toHaveLength(count+1)
  expect(await save('Export CSV')).toEqual(csv)
  await button(page,'Refresh').click()
  await expect(page.locator('.staff-stat strong').first()).toHaveText(String(count+1))
  await expect(ok.locator('strong')).toHaveText(String(oldOK+1))
  await expect(page.getByText('1 new response',{exact:true})).toBeVisible()
  await button(page,'Staff access').click()
  await button(page,'Lock').click()
  await expect(page.getByLabel('Access key')).toBeVisible()
  await expect(page.locator('table')).toHaveCount(0)
})

test('T14 T29 stale state, date race and empty day', async ({page}) => {
  await staff(page)
  await page.route('**/admin/overview?*',route=>route.fulfill({status:503,json:{}}),{times:1})
  await button(page,'Refresh').click()
  await expect(page.getByText('Last update failed.')).toBeVisible()
  await expect(button(page,'Export CSV')).toBeDisabled()
  await page.route('**/admin/overview?date=2000-01-02',async route=>{
    await new Promise(r=>setTimeout(r,1000))
    await route.continue()
  })
  for(const date of ['2000-01-02','2000-01-03']) {
    await button(page,/Business date/).click()
    await page.getByLabel('Date (YYYY-MM-DD)').fill(date)
    await button(page,'Apply').click()
  }
  await expect(page.getByText('No responses for this day.')).toBeVisible()
  await page.waitForTimeout(1100)
  await expect(button(page,/Business date/)).toContainText('3 Jan 2000')
  await expect(page.locator('.staff-stat strong')).toHaveText(['0','0','0','0'])
  await expect(page.locator('.staff-percent')).toHaveText(['—','—','—'])
  await expect(page.locator('.staff-snapshot b')).toHaveCount(0)
})

test('T30 unauthorised redirects, 15 minutes inactive',async ({page})=>{
  await page.clock.install()
  await staff(page)
  await page.clock.fastForward(901000)
  await expect(page.getByLabel('Access key')).toBeVisible()
  await staff(page)
  await page.route('**/admin/overview?*',route=>route.fulfill({status:401,json:{}}))
  await button(page,'Refresh').click()
  await expect(page.getByText('Check your access key.')).toBeVisible()
  await expect(page.locator('table')).toHaveCount(0)
})

test('T27 T28 T31 breakpoints, reduced motion, missing artwork and English copy',async ({page})=>{
  await page.route('**/signal-*.png',route=>route.abort())
  for(const [width,height] of [[320,640],[390,844],[640,360],[768,1024],[960,768],[1280,720],[1440,960]]) {
    await page.setViewportSize({width,height})
    for(const path of ['/','/survey','/admin']) {
      if(path==='/admin')await staff(page)
      else await page.goto(path)
      if(path==='/')await expect(page.getByText('Start survey')).toBeVisible()
      if(path==='/survey')await page.getByLabel('Good',{exact:true}).check()
      if(width===320)await axe(page)
      const copy = await page.locator('body').innerText()
      expect(copy).not.toMatch(/Week [23]|prototype|fictional|[\u4E00-\u9FFF]/i)
      expect(copy.includes('SWE309')).toBe(path !== '/admin')
      expect(await page.evaluate(()=>document.documentElement.scrollWidth),path+' at '+width).toBeLessThanOrEqual(width)
      if(width>=1280 && path!=='/admin'){
        const bounds=await page.locator('.cta').boundingBox()
        expect(bounds!.y+bounds!.height).toBeLessThanOrEqual(height)
      }
    }
  }
})

test('T06 T28 T29 timed out, preserved through home, retried after 503 and confirmed', async ({page}) => {
  await page.clock.install()
  const payloads: string[] = []
  let release!: () => void
  const delay = new Promise<void>(resolve => {release = resolve})
  await page.route(api,async route => {
    payloads.push(route.request().postData()!)
    switch (payloads.length) {
      case 1: await delay; await route.abort(); break
      case 2: await route.fulfill({status:503,json:{error:{code:'db_busy'}}}); break
      default: await route.continue()
    }
  })
  await page.goto('/survey')
  await page.getByLabel('Poor',{exact:true}).check()
  await button(page,'Submit rating').click()
  await expect(button(page,'Submitting…')).toBeDisabled()
  await expect.poll(()=>payloads.length).toBe(1)
  await page.clock.fastForward(8100)
  const retry = button(page,'Try again')
  await expect(retry).toBeFocused()
  release()
  await page.getByRole('link',{name:'Company A home'}).click()
  await page.getByRole('link',{name:'Start survey'}).click()
  await expect(page.getByLabel('Poor',{exact:true})).toBeChecked()
  await expect(retry).toBeFocused()
  await page.keyboard.press('Enter')
  await expect.poll(()=>payloads.length).toBe(2)
  await expect(retry).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading',{name:'Thank you!'})).toBeFocused()
  expect(payloads).toEqual([payloads[0],payloads[0],payloads[0]])
})

test('T12 T17 T18 reject altered export and clear key after failed unlock', async ({page}) => {
  await page.goto('/admin')
  await axe(page)
  const field = page.getByLabel('Access key')
  await field.fill('invalid')
  await button(page,'Unlock').click()
  await expect(page.getByRole('alert')).toHaveText('Check your access key.')
  await expect(field).toHaveValue('')
  await staff(page)
  let downloaded = false
  page.on('download',()=>{downloaded = true})
  await page.route('**/admin/export.csv?*', async route=>{
    const response=await route.fetch()
    const body=await response.body()
    body[0] ^= 1
    await route.fulfill({response,body})
  })
  await button(page,'Export CSV').click()
  await expect(page.getByRole('alert')).toContainText('does not match this snapshot')
  await expect(button(page,'Export CSV')).toBeDisabled()
  await expect(button(page,'Save verification file')).toHaveCount(0)
  expect(downloaded).toBe(false)
})

test('T27 T28 dialog fits a narrow viewport and keeps keyboard focus',async ({page,request})=>{
  const result=await request.post(api,{data:{rating:'OK',submission_key:randomUUID()}})
  const {response_id}=await result.json()
  await page.setViewportSize({width:320,height:640})
  await staff(page)
  const field = page.getByLabel('Find by response ID')
  await field.fill(response_id)
  await field.press('Enter')
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText(response_id)
  await axe(page)
  for(const [width,height] of [[320,640],[390,844],[640,360],[768,1024],[1280,720],[1440,960]]){
    await page.setViewportSize({width,height})
    expect(await dialog.evaluate(el=>el.scrollWidth-el.clientWidth)).toBe(0)
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
  }
  await page.keyboard.press('Escape')
  await expect(field).toBeFocused()
})
