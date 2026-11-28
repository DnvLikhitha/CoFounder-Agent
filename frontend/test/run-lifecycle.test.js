import assert from 'node:assert/strict'
import test from 'node:test'
import { createClient } from '../src/lib/client.js'
import { readExport } from '../src/lib/exports.js'
import { createSubmissionKeys } from '../src/lib/submission.js'
import { watchRun } from '../src/lib/watch-run.js'

test('reconnects by fetching the current snapshot before opening live SSE again', async () => {
  const calls = []
  let streams = 0
  let status = 'running'
  const client = {
    snapshot: async () => {
      calls.push('snapshot')
      return { status }
    },
    async *events() {
      calls.push('stream')
      streams += 1
      if (streams === 2) status = 'awaiting_review'
      yield { type: 'snapshot' }
    },
  }
  const updates = []
  await watchRun(client, 'run-id', (update) => updates.push(update), new AbortController().signal, async () => {})
  assert.deepEqual(calls, ['snapshot', 'stream', 'snapshot', 'snapshot', 'snapshot', 'stream', 'snapshot'])
  assert.ok(updates.some(({ connection }) => connection === 'reconnecting'))
  assert.equal(updates.at(-1).run.status, 'awaiting_review')
})

test('stops automatic reconnects and reports a backend connection failure', async () => {
  const client = createClient(async () => { throw new TypeError('Network error') })
  const updates = []
  await watchRun(client, 'run-id', (update) => updates.push(update), new AbortController().signal, async () => {})
  assert.equal(updates.length, 4)
  assert.equal(updates.at(-1).connection, 'error')
  assert.match(updates.at(-1).message, /Could not connect to FastAPI/)
})

test('reads split SSE chunks without passing replay cursors or authorization', async () => {
  const encoder = new TextEncoder()
  const client = createClient(async (url, options) => {
    assert.equal(url, '/api/v1/runs/abc/events')
    assert.equal(options.headers, undefined)
    const stream = new ReadableStream({ start(controller) {
      controller.enqueue(encoder.encode(': keepalive\n\ndata: {"type":"agent_sta'))
      controller.enqueue(encoder.encode('rted","agent":"market_research"}\n\n'))
      controller.close()
    } })
    return new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } })
  })
  const events = []
  for await (const event of client.events('abc', new AbortController().signal)) events.push(event)
  assert.deepEqual(events, [{ type: 'agent_started', agent: 'market_research' }])
})

test('retains idempotency for an uncertain submission and resets on a new submission', () => {
  let key = 0
  const keys = createSubmissionKeys(() => String(++key))
  const draft = { problem: 'Validate an idea', domain: null, geography: null }
  assert.equal(keys.get(draft), '1')
  assert.equal(keys.get({ ...draft }), '1')
  assert.equal(keys.get({ ...draft, domain: 'SaaS' }), '2')
  keys.reset()
  assert.equal(keys.get(draft), '3')
})

test('checks PDF, Markdown and PowerPoint downloads and sanitizes invalid names', async () => {
  for (const [format, mime, content, extension] of [
    ['pdf', 'application/pdf', '%PDF-fake', 'pdf'],
    ['markdown', 'text/markdown', '# Title', 'md'],
    ['pptx', 'application/vnd.openxmlformats-officedocument.presentationml.presentation', 'PK\u0003\u0004fake', 'pptx'],
  ]) {
    const response = new Response(content, { headers: {
      'Content-Type': mime, 'Content-Disposition': 'attachment; filename="wrong.html"',
    } })
    assert.equal((await readExport(response, format)).filename, `startup-plan.${extension}`)
  }
  await assert.rejects(readExport(new Response('<html>'), 'pdf'), /valid export file/)
})
