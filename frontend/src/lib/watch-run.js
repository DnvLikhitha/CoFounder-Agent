const MAX_ATTEMPTS = 4

function wait(ms, signal) {
  return new Promise((resolve) => {
    if (signal.aborted) return resolve()
    const timer = setTimeout(finish, ms)
    signal.addEventListener('abort', finish, { once: true })
    function finish() {
      clearTimeout(timer)
      signal.removeEventListener('abort', finish)
      resolve()
    }
  })
}

export async function watchRun(client, runId, update, signal, pause = wait) {
  let failures = 0
  let run
  async function refresh() {
    run = await client.snapshot(runId, signal)
    if (!signal.aborted) update({ run, connection: 'ready' })
    return run.status === 'running'
  }
  while (!signal.aborted) {
    try {
      if (!await refresh()) return
      for await (const event of client.events(runId, signal)) {
        if (signal.aborted || !await refresh()) return
        if (event.type.startsWith('agent_')) failures = 0
      }
      // The run may have reached review or completion before the stream opened.
      if (!await refresh()) return
      throw new Error('The progress stream disconnected.')
    } catch (error) {
      if (signal.aborted) return
      failures += 1
      if (error.status === 404 || failures >= MAX_ATTEMPTS) {
        update({ run, connection: 'error', message: error.message })
        return
      }
      update({ run, connection: 'reconnecting', message: 'Reconnecting to the backend…' })
      await pause(400 * 2 ** (failures - 1), signal)
    }
  }
}
