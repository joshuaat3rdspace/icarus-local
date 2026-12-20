/**
 * Opt-in, synthetic Chrome for Testing integration.
 * Run node icarus/test_extension_live.js with Playwright Chromium installed.
 * Real manifest is checked first. A disposable copy then receives example.com
 * only, in place of a toolbar click. No real page or model is contacted.
 */
'use strict'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { spawnSync } = require('node:child_process')
const { chromium } = require(path.join(os.homedir(), '.local/share/icarus/chrome/node_modules/playwright'))
const source = path.join(__dirname, 'extension')
const id = fs.readFileSync(path.join(__dirname, 'extension_id'), 'utf8').trim()
const origin = 'https://example.com'
const canonical = ['activeTab', 'nativeMessaging', 'scripting', 'sidePanel']
const fixture = '<!doctype html><title>Fixture</title><h1>Bluebird</h1>' +
  '<button onclick="this.textContent=\'Opened\'">Open details</button>' +
  '<label>Search<input type="text" placeholder="Search"></label>'

async function browser(root, extension, exercise) {
  const bin = chromium.executablePath()
  assert.match(bin, /Google Chrome for Testing\.app/)
  assert.ok(fs.existsSync(bin), 'Install Playwright Chromium first')
  const ctx = await chromium.launchPersistentContext(path.join(root, 'profile'), {
    executablePath: bin, channel: 'chromium', headless: true,
    env: {HOME: root, TMPDIR: root, PATH: '/usr/bin:/bin:/usr/sbin:/sbin'},
    args: ['--disable-background-networking', '--disable-component-update',
      '--no-first-run', '--no-default-browser-check', '--host-resolver-rules=MAP * ~NOTFOUND',
      '--disable-extensions-except=' + extension, '--load-extension=' + extension]
  })
  try {
    await ctx.route('**/*', route => route.request().url().startsWith('chrome-extension://' + id + '/')
      ? route.continue() : route.request().url() === origin + '/'
      ? route.fulfill({status: 200, contentType: 'text/html', body: fixture}) : route.abort())
    ctx.setDefaultTimeout(8000)
    const worker = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker')
    assert.equal(worker.url(), 'chrome-extension://' + id + '/worker.js')
    const granted = await worker.evaluate(() => chrome.permissions.getAll())
    assert.deepEqual(granted.permissions.sort(), canonical)
    assert.deepEqual(granted.origins || [], exercise ? [origin + '/*'] : [])
    if (exercise) await panelTest(ctx)
  } finally {
    await ctx.close()
  }
}

async function main() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'icarus-extension-'))
  try {
    const original = path.join(tmp, 'release')
    fs.mkdirSync(original)
    await browser(original, source, false)
    console.log('PASS  Unmodified service worker, pinned extension ID and permissions.')
    const scratch = path.join(tmp, 'test')
    const copy = path.join(scratch, 'extension')
    fs.mkdirSync(scratch)
    fs.cpSync(source, copy, {recursive:true})
    const file = path.join(copy, 'manifest.json')
    const manifest = JSON.parse(fs.readFileSync(file,'utf8'))
    manifest.host_permissions = [origin + '/*']
    fs.writeFileSync(file, JSON.stringify(manifest))
    fs.writeFileSync(path.join(copy,'fixture.js'), '(' + mockNative.toString() + ')()')
    const panel = path.join(copy,'panel.html')
    fs.writeFileSync(panel,fs.readFileSync(panel,'utf8').replace('<script type="module"', '<script src="fixture.js"></script><script type="module"'))
    await browser(scratch, copy, true)
  } finally {
    fs.rmSync(tmp, {recursive:true, force:true})
  }
}

if (process.argv[2] === '--sandbox') {
  main().catch(e => { console.error(e.message.slice(0, 500)); process.exitCode = 1 })
} else {
  const policy = '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))'
  const run = spawnSync('/usr/bin/sandbox-exec', ['-p', policy, process.execPath, __filename, '--sandbox'],
    {stdio: 'inherit', timeout: 240000})
  process.exitCode = run.status ?? 1
}

// Loaded only by the scratch extension. Never call a real Native Messaging host.
function mockNative() {
  window.fixtureMessages = []
  const listen = () => {
    const listeners = new Set()
    return {
      addListener: f => listeners.add(f), removeListener: f => listeners.delete(f),
      dispatch(value) { for (const fn of listeners) fn(value) }
    }
  }
  chrome.runtime.connectNative = () => {
    const onMessage = listen(), onDisconnect = listen()
    return { onMessage, onDisconnect, disconnect() {},
      postMessage(msg) {
        let reply = {type:'pong'}
        if (msg.type === 'ask') {
          window.fixtureMessages.push(msg)
          const button = msg.page.controls.find(c => c.kind === 'button')
          const input = msg.page.controls.find(c => c.kind === 'input')
          const action = msg.prompt.includes('click') ? {kind:'click',id:button.id,text:''}
            : msg.prompt.includes('fill') ? {kind:'fill',id:input.id,text:'Bluebird'} : null
          reply = {type:'result',answer:'Fixture ' + window.fixtureMessages.length, action}
        }
        queueMicrotask(() => onMessage.dispatch(reply))
      }
    }
  }
}

async function panelTest(ctx) {
  const page = await ctx.newPage()
  await page.goto(origin + '/')
  const panel = await ctx.newPage()
  const faults = []
  panel.on('pageerror', e => faults.push(e.message))
  await panel.goto('chrome-extension://' + id + '/panel.html')
  await page.bringToFront()
  await panel.waitForFunction(() => Array.isArray(window.fixtureMessages) && !!document.getElementById('ask').onclick, undefined, {polling: 100})
  const ask = async (prompt, step) => {
    await panel.evaluate(value => {
      const box = document.querySelector('#prompt')
      box.value = value
      box.dispatchEvent(new Event('input', {bubbles:true}))

    }, prompt)
    await panel.locator('#ask').click()
    try {
      await panel.waitForFunction(n => document.querySelector('#answer').textContent === 'Fixture ' + n,
        step, {polling:100,timeout:6000})
    } catch {
      throw Error('Panel status: ' + await panel.locator('#status').textContent() + ' ' + faults.join(' '))
    }
  }
  const click = id => panel.locator('#' + id).click()
  await ask('Describe the page',1)
  const msg = await panel.evaluate(() => window.fixtureMessages[0])
  assert.equal(msg.page.origin, origin)
  assert.ok(msg.page.text.includes('Bluebird'))
  assert.equal(msg.screenshot, undefined)
  assert.deepEqual(msg.page.controls.map(c => c.kind), ['button', 'input'])
  await ask('Please click Open details',2)
  assert.equal(await page.locator('button').innerText(), 'Open details')
  await click('cancel')
  assert.equal(await page.locator('button').innerText(), 'Open details')
  await ask('Please fill Search',3)
  assert.equal(await page.locator('input').inputValue(), '')
  await click('apply')
  await page.waitForFunction(() => document.querySelector('input').value === 'Bluebird')
  await ask('Please click Open details',4)
  await click('apply')
  await page.waitForFunction(() => document.querySelector('button').textContent === 'Opened')
  await ask('Please click the button',5)
  await page.locator('button').evaluate(b => { b.textContent = 'Changed' })
  await click('apply')
  await panel.waitForFunction(() => document.querySelector('#status').textContent.includes('Stopped'),
    undefined, {polling:100})
  assert.equal(await page.locator('button').innerText(), 'Changed')
  await page.evaluate(() => { const box=document.createElement('input'); box.type='password'; document.body.append(box) })
  await click('ask')
  await panel.waitForFunction(() => document.querySelector('#status').textContent.includes('sensitive fields'),
    undefined, {polling:100})
  assert.equal(await panel.evaluate(() => window.fixtureMessages.length),5)
  assert.deepEqual(faults,[])
  console.log('PASS  Scratch panel read, preview, cancel, fill, click, stale control and sensitive field with mock host and example.com grant.')
}
