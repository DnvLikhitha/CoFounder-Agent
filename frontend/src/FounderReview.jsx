import { useRef, useState } from 'react'
import { Check, ClipboardCheck, Pencil } from 'lucide-react'
import { AgentResult } from './OutputSection.jsx'

export function FounderReview({ review, client, runId, refresh }) {
  const [editing, setEditing] = useState(false)
  const [feedback, setFeedback] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)

  async function submit(decision) {
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    try {
      await client.resume(runId, { review_id: review.id, decision, feedback: feedback.trim() || null })
      refresh()
    } catch (error) {
      setError(error.message)
    } finally {
      setBusy(false)
      pending.current = false
    }
  }

  return (
    <section className="panel review" aria-labelledby="review-heading">
      <div className="review-heading">
        <span className="feature-icon"><ClipboardCheck aria-hidden="true" /></span>
        <div><h2 id="review-heading">Review pricing strategy</h2>
          <p className="muted">Financial projections will use the prices you approve.</p></div>
      </div>
      <AgentResult step={{ ...review, id: 'pricing_strategy' }} />
      {error && <p className="notice error" role="alert">{error} <button onClick={refresh}>Refresh run</button></p>}
      {editing ? (
        <form className="revision-form" onSubmit={(event) => { event.preventDefault(); void submit('revise') }}>
          <label htmlFor="pricing-feedback">What should change?</label>
          <textarea id="pricing-feedback" className="input-surface" rows={3} required maxLength={2000}
            value={feedback} onChange={(event) => setFeedback(event.target.value)} />
          <div className="actions">
            <button className="primary" disabled={busy || !feedback.trim()}>Regenerate pricing</button>
            <button type="button" disabled={busy} onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </form>
      ) : (
        <div className="actions">
          <button className="primary" disabled={busy} onClick={() => submit('approve')}><Check size={16} aria-hidden="true" /> Approve pricing</button>
          <button disabled={busy} onClick={() => setEditing(true)}><Pencil size={15} aria-hidden="true" /> Request changes</button>
        </div>
      )}
    </section>
  )
}
