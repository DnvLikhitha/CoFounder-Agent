import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { fileURLToPath } from 'node:url'
import { setTimeout as delay } from 'node:timers/promises'
import test from 'node:test'
import { chromium } from 'playwright'

const root = fileURLToPath(new URL('../..', import.meta.url))
const vite = fileURLToPath(new URL('../node_modules/vite/bin/vite.js', import.meta.url))
const frontend = new URL('../', import.meta.url)
const base = 'http://127.0.0.1:5173'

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
  const web = start(t, process.execPath, [vite], {
    cwd: frontend, env: { ...process.env, API_PROXY_TARGET: 'http://127.0.0.1:8001' },
  })
  await Promise.all([waitFor(base, web), waitFor('http://127.0.0.1:8001/health', api)])

  let streams = 0
  await page.route('**/api/v1/runs/*/events', (route) => {
    streams += 1
    return streams === 1 ? route.abort() : route.continue()
  })
  await page.goto(base)
  const idea = 'Students need better access to verified flexible internships.'
  await page.getByLabel('What problem are you solving?').fill(idea)
  await page.getByRole('button', { name: 'Generate startup plan' }).click()
  await page.getByRole('heading', { name: 'Agent progress' }).waitFor()
  const url = page.url()
  const reviewMarker = page.getByRole('heading', { name: 'Review pricing strategy' })
  await reviewMarker.waitFor({ timeout: 35000 })
  assert.ok(streams > 1)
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
  await page.getByLabel('Agent result').selectOption('pitch_deck')
  await page.getByText('Slide 1 of 12').waitFor()
  await page.getByRole('button', { name: 'Next slide' }).click()
  await page.getByText('Slide 2 of 12').waitFor()
  assert.equal(await page.getByText('Evaluator scores').count(), 0)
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
