import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { setTimeout as delay } from 'node:timers/promises'
import test from 'node:test'
import { chromium } from 'playwright'
import { createServer } from 'vite'

const root = fileURLToPath(new URL('../..', import.meta.url))
const frontend = fileURLToPath(new URL('../', import.meta.url))
const port = process.env.TEST_FRONTEND_PORT || '5173'
const base = 'http://127.0.0.1:' + port

async function capture(page, name) {
  if (process.env.TEST_SCREENSHOTS) {
    await page.screenshot({ path: join(process.env.TEST_SCREENSHOTS, name + '.png') })
  }
}

function start(t, command, args, options) {
  let output = ''
  const child = spawn(command, args, { windowsHide: true, ...options })
  child.stdout.on('data', (part) => { output += part })
  child.stderr.on('data', (part) => { output += part })
  child.on('error', (error) => { output += error.message })
  t.after(async () => {
    if (child.exitCode !== null || child.pid == null) return
    const exited = once(child, 'exit')
    child.kill()
    await exited
  })
  return { child, output: () => output }
}

async function waitFor(url, server) {
  for (let count = 0; count < 160; count += 1) {
    if (server.child.exitCode !== null) throw new Error(server.output())
    try {
      if ((await fetch(url)).ok) return
    } catch {
      // The service is starting.
    }
    await delay(250)
  }
  throw new Error(`Service unavailable at ${url}\n${server.output()}`)
}

test('React and FastAPI complete the 16-agent workflow through PostgreSQL', { timeout: 120000 }, async (t) => {
  assert.ok(process.env.TEST_DATABASE_URL, 'Set TEST_DATABASE_URL to an isolated PostgreSQL database.')
  const browser = await chromium.launch()
  t.after(() => browser.close())
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  const api = start(t, process.env.TEST_PYTHON || 'python', ['-m', 'backend.tests.serve_fixture'], { cwd: root })
  const web = await createServer({
    root: frontend,
    configFile: join(frontend, 'vite.config.js'),
    server: {
      port: Number(port),
      proxy: {
        '/api/v1': {
          target: 'http://127.0.0.1:8001',
          configure: (proxy) => {
            // An alternate test port can coexist with a developer server on 5173.
            if (port !== '5173') proxy.on('proxyReq', (request) => {
              if (request.hasHeader('origin')) request.setHeader('origin', 'http://127.0.0.1:5173')
            })
          },
        },
      },
    },
  })
  t.after(() => web.close())
  await Promise.all([web.listen(), waitFor('http://127.0.0.1:8001/health', api)])

  const recovery = await browser.newPage({ colorScheme: 'dark' })
  const runModule = '**/src/RunPage.jsx*'
  await recovery.route(runModule, (route) => route.abort())
  await recovery.goto(base + '/run/00000000-0000-0000-0000-000000000000')
  assert.equal(await recovery.locator('html').getAttribute('data-theme'), 'dark')
  await recovery.getByRole('heading', { name: 'Could not load the startup plan' }).waitFor()
  await recovery.getByRole('navigation', { name: 'Main navigation' }).waitFor()
  await recovery.unroute(runModule)
  await recovery.getByRole('button', { name: 'Reload page' }).click()
  await recovery.getByRole('alert').filter({ hasText: 'Run not found' }).waitFor()
  await recovery.close()

  const pageErrors = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
  let streams = 0
  await page.route('**/api/v1/runs/*/events', (route) => {
    streams += 1
    return streams === 1 ? route.abort() : route.continue()
  })
  await page.goto(base)
  await page.getByRole('link', { name: 'Start a run' }).click()
  assert.equal(await page.getByLabel('What problem are you solving?').evaluate((field) => field === field.ownerDocument.activeElement), true)
  await page.evaluate(() => globalThis.document.fonts.ready.then(() => undefined))
  for (const width of [320, 768, 1440, 1920]) {
    await page.setViewportSize({ width, height: 950 })
    assert.ok(await page.evaluate(() => globalThis.document.documentElement.scrollWidth <= globalThis.innerWidth), `Workspace overflows at ${width}px`)
  }
  await page.setViewportSize({ width: 1440, height: 960 })
  await page.getByLabel('What problem are you solving?').blur()
  await page.evaluate(() => globalThis.scrollTo(0, 0))
  await capture(page, 'workspace-light')
  await page.getByRole('button', { name: 'Collapse sidebar' }).click()
  assert.equal(await page.getByRole('button', { name: 'Expand sidebar' }).getAttribute('aria-expanded'), 'false')
  await page.getByRole('button', { name: 'Expand sidebar' }).click()
  await page.getByRole('button', { name: 'Switch to dark theme' }).click()
  const appModule = '**/src/main.jsx*'
  await page.route(appModule, (route) => route.abort())
  await page.reload()
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark')
  assert.equal(await page.locator('meta[name="color-scheme"]').getAttribute('content'), 'dark')
  await page.unroute(appModule)
  await page.reload()
  await page.getByRole('button', { name: 'Switch to light theme' }).waitFor()
  await capture(page, 'workspace-dark')
  await page.getByRole('button', { name: 'Switch to light theme' }).click()
  await page.setViewportSize({ width: 390, height: 844 })
  await capture(page, 'workspace-mobile')
  const idea = 'Students need better access to verified flexible internships.'
  await page.getByLabel('What problem are you solving?').fill(idea)
  await page.getByRole('button', { name: 'Generate startup plan' }).click()
  try {
    await page.getByRole('heading', { name: 'Agent progress' }).waitFor({ timeout: 15000 })
  } catch (error) {
    throw new Error(`Run page did not open. Browser errors: ${pageErrors.join(', ')}. Page: ${(await page.locator('body').innerText()).slice(0, 500)}`, { cause: error })
  }
  const url = page.url()
  const reviewMarker = page.getByRole('heading', { name: 'Review pricing strategy' })
  await reviewMarker.waitFor({ timeout: 35000 })
  await capture(page, 'pricing-review-mobile')
  assert.ok(streams >= 2, 'The browser should reconnect after the first stream is aborted')
  assert.match(await page.getByRole('region', { name: 'Review pricing strategy' }).innerText(), /\$125/)
  await page.getByRole('button', { name: 'Request changes' }).click()
  await page.getByLabel('What should change?').fill('Reduce the campus pilot price to $100 a month.')
  await page.getByRole('button', { name: 'Regenerate pricing' }).click()
  await page.getByRole('region', { name: 'Review pricing strategy' }).getByRole('cell', { name: /^\$100(?:\.00)?$/ }).waitFor({ timeout: 35000 })
  await page.getByRole('button', { name: 'Approve pricing' }).click()
  await page.getByText('16 of 16 agents finished').waitFor({ timeout: 35000 })
  await page.getByRole('heading', { name: 'Export plan' }).waitFor()
  await page.getByLabel('Agent result').selectOption('financial_projections')
  await page.getByText('Revenue and net profit by month (USD)').waitFor()
  await page.getByRole('table', { name: 'Monthly projections' }).waitFor()
  await page.getByLabel('Agent result').selectOption('market_research')
  await page.getByRole('link', { name: 'Campus internship report' }).waitFor()
  await page.getByLabel('Agent result').selectOption('executive_summary')
  assert.equal(await page.getByRole('link', { name: 'the pilot report' }).getAttribute('href'), 'https://example.com/pilot')
  assert.equal(await page.locator('strong:visible').filter({ hasText: 'pilot findings' }).count(), 1)
  await page.getByLabel('Agent result').selectOption('pitch_deck')
  await page.getByText('Slide 1 of 12').waitFor()
  await page.getByRole('button', { name: 'Next slide' }).click()
  await page.getByText('Slide 2 of 12').waitFor()
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  const copyButton = page.getByRole('button', { name: 'Copy result' })
  const copyStatus = page.getByRole('status').filter({ hasText: 'Copied to clipboard' })
  await copyButton.click()
  await copyStatus.waitFor()
  const copied = await page.evaluate(() => globalThis.navigator.clipboard.readText())
  assert.equal(JSON.parse(copied).slides.length, 12)
  await copyStatus.waitFor({ state: 'detached', timeout: 5000 })
  await copyButton.click()
  await copyStatus.waitFor()
  await page.setViewportSize({ width: 1440, height: 960 })
  await page.getByRole('button', { name: 'View results' }).click()
  await capture(page, 'run-results')
  await page.setViewportSize({ width: 390, height: 844 })
  assert.ok(await page.evaluate(() => globalThis.document.documentElement.scrollWidth <= globalThis.innerWidth))
  for (const [label, extension] of [['Markdown', 'md'], ['PDF', 'pdf'], ['PowerPoint', 'pptx']]) {
    const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: label }).click()])
    assert.ok(download.suggestedFilename().endsWith(`.${extension}`))
    assert.equal(await download.failure(), null)
    await page.getByRole('link', { name: /^Save run-/ }).waitFor()
  }
  await page.getByRole('link', { name: 'Run history' }).click()
  const row = page.getByRole('listitem').filter({ hasText: idea }).filter({ has: page.locator(`a[href="${new URL(url).pathname}"]`) })
  await row.getByRole('link').waitFor()
  assert.ok((await page.getByRole('complementary').boundingBox()).height < 80)
  await capture(page, 'run-history')
  page.once('dialog', (dialog) => dialog.accept())
  await row.getByRole('button', { name: 'Delete' }).click()
  await row.waitFor({ state: 'detached' })
  await page.goto(url)
  await page.getByRole('alert').filter({ hasText: 'Run not found' }).waitFor()

  await page.getByRole('link', { name: 'New run' }).click()
  await page.getByLabel('What problem are you solving?').fill(idea + ' (partial output check)')
  await page.getByRole('button', { name: 'Generate startup plan' }).click()
  await reviewMarker.waitFor({ timeout: 35000 })
  const partialPath = new URL(page.url()).pathname
  await page.getByRole('button', { name: 'Approve pricing' }).click()
  await page.getByText('Some results are incomplete or have limited evidence.', { exact: false }).waitFor({ timeout: 35000 })
  await page.getByText('The output could not be verified and was withheld.').waitFor()
  assert.equal(await page.getByLabel('Agent result').locator('option[value="risk_register"]').count(), 0)
  const gone = await page.request.delete(base + '/api/v1/runs/' + partialPath.split('/').at(-1))
  assert.equal(gone.status(), 204)
  await page.route('**/api/v1/runs?offset=0', (route) => route.abort())
  await page.getByRole('link', { name: 'Run history' }).click()
  await page.getByRole('alert').filter({ hasText: 'Could not connect to FastAPI' }).waitFor()
})
