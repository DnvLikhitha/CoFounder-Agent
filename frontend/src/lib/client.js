import { createParser } from 'eventsource-parser'
import { readExport } from './exports.js'

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

export function createClient(fetcher = globalThis.fetch) {
  async function request(path, options = {}) {
    let response
    try {
      response = await fetcher(`/api/v1/runs${path}`, options)
    } catch (error) {
      if (options.signal?.aborted) throw error
      throw new ApiError('Could not connect to FastAPI. Check that the backend is running.')
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}))
      const message = response.status >= 500
        ? 'Could not reach FastAPI. Check that the backend is running.'
        : 'The backend could not complete the request.'
      throw new ApiError(body.detail || message, response.status)
    }
    return response
  }

  function post(body, signal, headers = {}) {
    return {
      method: 'POST', signal, headers: { 'Content-Type': 'application/json', ...headers },
      body: body == null ? undefined : JSON.stringify(body),
    }
  }

  const runPath = (id) => `/${encodeURIComponent(id)}`
  return {
    startRun: async (input, { signal, idempotencyKey } = {}) =>
      (await request('', post(input, signal, idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {}))).json(),
    history: async (offset, signal) => (await request(`?offset=${offset}`, { signal })).json(),
    snapshot: async (id, signal) => (await request(runPath(id), { signal })).json(),
    resume: async (id, decision) => request(`${runPath(id)}/resume`, post(decision)),
    remove: async (id) => request(runPath(id), { method: 'DELETE' }),
    downloadExport: async (id, format, { signal } = {}) =>
      readExport(await request(`${runPath(id)}/exports/${format}`, { signal }), format),
    async *events(id, parentSignal) {
      const requestController = new AbortController()
      const signal = AbortSignal.any([parentSignal, requestController.signal])
      let reader
      let timer
      const armTimeout = () => {
        clearTimeout(timer)
        timer = setTimeout(() => requestController.abort(), 25000)
      }
      try {
        armTimeout()
        const response = await request(`${runPath(id)}/events`, { signal })
        if (response.status === 204) return
        if (!response.body || !response.headers.get('Content-Type')?.startsWith('text/event-stream')) {
          throw new ApiError('The backend returned an invalid progress stream.')
        }
        const events = []
        const parser = createParser({ onEvent: ({ data }) => events.push(JSON.parse(data)) })
        const decoder = new TextDecoder()
        reader = response.body.getReader()
        for (;;) {
          const chunk = await reader.read()
          if (chunk.done) return
          armTimeout()
          parser.feed(decoder.decode(chunk.value, { stream: true }))
          for (const event of events.splice(0)) yield event
        }
      } finally {
        clearTimeout(timer)
        if (reader) await reader.cancel().catch(() => {})
        requestController.abort()
      }
    },
  }
}
