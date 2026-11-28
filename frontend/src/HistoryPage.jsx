import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Status } from './AgentProgressTracker.jsx'

export function HistoryPage({ client }) {
  const [offset, setOffset] = useState(0)
  const [refresh, setRefresh] = useState(0)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [deleting, setDeleting] = useState(null)

  useEffect(() => {
    const request = new AbortController()
    client.history(offset, request.signal).then((data) => {
      if (!request.signal.aborted) {
        if (!data.items.length && offset > 0) setOffset(Math.max(0, offset - 25))
        else setResult(data)
      }
    }).catch((error) => {
      if (!request.signal.aborted) setError(error.message)
    })
    return () => request.abort()
  }, [client, offset, refresh])

  function reload() {
    setError('')
    setResult(null)
    setRefresh((value) => value + 1)
  }

  function changePage(page) {
    setResult(null)
    setOffset(page)
  }

  async function remove(item) {
    if (!window.confirm('Delete this run and its saved results?')) return
    setDeleting(item.run_id)
    setError('')
    try {
      await client.remove(item.run_id)
      reload()
    } catch (error) {
      setError(error.message)
    } finally {
      setDeleting(null)
    }
  }

  return (
    <section className="panel">
      <div className="section-heading"><h1>Run history</h1><Link to="/">New run</Link></div>
      {error && <p className="notice error" role="alert">{error} <button onClick={reload}>Refresh history</button></p>}
      {!result && !error && <p role="status">Loading run history…</p>}
      {result?.items.length === 0 && <p className="muted">Your startup plans will appear here.</p>}
      <ul className="history-list">
        {result?.items.map((item) => (
          <li key={item.run_id}>
            <div>
              <Link to={`/run/${item.run_id}`}>{item.input.problem}</Link>
              <p className="muted"><time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString()}</time></p>
            </div>
            <div className="actions">
              <Status status={item.status} />
              <button disabled={Boolean(deleting) || item.status === 'running'} onClick={() => remove(item)}>Delete</button>
            </div>
          </li>
        ))}
      </ul>
      <div className="actions">
        {offset > 0 && <button onClick={() => changePage(offset - 25)}>Previous</button>}
        {result?.next_offset != null && <button onClick={() => changePage(result.next_offset)}>Next</button>}
      </div>
    </section>
  )
}
