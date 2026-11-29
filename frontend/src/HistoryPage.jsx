import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, ChevronLeft, ChevronRight, Clock3, FileText, LoaderCircle, Plus, Trash2 } from 'lucide-react'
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
    <section className="history-page">
      <div className="page-heading">
        <div><h1>Run history</h1><p className="muted">Reopen previous startup plans and pricing reviews.</p></div>
        <Link className="button primary" to="/"><Plus size={17} aria-hidden="true" /> Start a run</Link>
      </div>
      <div className="panel history-panel">
      <h2 className="history-table-heading">Saved runs</h2>
      {error && <p className="notice error" role="alert">{error} <button onClick={reload}>Refresh history</button></p>}
      {!result && !error && <p className="loading-state" role="status"><LoaderCircle className="spinner" aria-hidden="true" /> Loading run history…</p>}
      {result?.items.length === 0 && <div className="empty-state">
        <span className="feature-icon"><Clock3 aria-hidden="true" /></span><h3>No runs yet</h3>
        <p className="muted">Your startup plans will appear here.</p><Link to="/" className="text-link">Start a run <ArrowRight size={15} aria-hidden="true" /></Link>
      </div>}
      <ul className="history-list">
        {result?.items.map((item) => (
          <li key={item.run_id}>
            <span className="history-icon"><FileText aria-hidden="true" /></span>
            <div className="history-info">
              <Link to={`/run/${item.run_id}`}>{item.input.problem}</Link>
              <p className="muted"><time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString()}</time></p>
            </div>
            <div className="actions">
              <Status status={item.status} />
              <button className="delete-button" disabled={Boolean(deleting) || item.status === 'running'} onClick={() => remove(item)}>
                {deleting === item.run_id ? <LoaderCircle size={15} className="spinner" aria-hidden="true" /> : <Trash2 size={15} aria-hidden="true" />}
                Delete
              </button>
            </div>
          </li>
        ))}
      </ul>
      {(offset > 0 || result?.next_offset != null) && <div className="actions history-pagination" aria-label="Pagination">
        {offset > 0 && <button onClick={() => changePage(offset - 25)}><ChevronLeft size={16} aria-hidden="true" /> Previous</button>}
        {result?.next_offset != null && <button onClick={() => changePage(result.next_offset)}>Next <ChevronRight size={16} aria-hidden="true" /></button>}
      </div>}
      </div>
    </section>
  )
}
