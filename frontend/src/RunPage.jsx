import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowDown, ArrowLeft, Download, LoaderCircle } from 'lucide-react'
import { AgentProgressTracker, Status } from './AgentProgressTracker.jsx'
import { FounderReview } from './FounderReview.jsx'
import { OutputSection } from './OutputSection.jsx'
import { watchRun } from './lib/watch-run.js'
import { startDownload } from './lib/exports.js'

export default function RunPage({ client }) {
  const { runId } = useParams()
  return <Run key={runId} client={client} runId={runId} />
}

function Run({ client, runId }) {
  const [view, update] = useState({})
  const [selected, select] = useState(null)
  const [epoch, setEpoch] = useState(0)
  const [resumeError, setResumeError] = useState('')
  const [resuming, setResuming] = useState(false)
  const outputHeading = useRef(null)
  const refresh = () => setEpoch((value) => value + 1)

  useEffect(() => {
    const request = new AbortController()
    void watchRun(client, runId, update, request.signal)
    return () => request.abort()
  }, [client, runId, epoch])

  async function resume() {
    setResuming(true)
    setResumeError('')
    try {
      await client.resume(runId)
      refresh()
    } catch (error) {
      setResumeError(error.message)
    } finally {
      setResuming(false)
    }
  }

  const { run, connection, message } = view
  const exportable = ['succeeded', 'partial'].includes(run?.status) && run.steps.some((step) => step.content != null)
  function jumpToOutput() {
    outputHeading.current?.focus({ preventScroll: true })
    outputHeading.current?.scrollIntoView({ block: 'start' })
  }
  return (
    <>
      <div className="page-heading run-heading">
        <div><Link className="text-link back-link" to="/history"><ArrowLeft size={16} aria-hidden="true" /> Run history</Link>
          <h1>Startup plan</h1></div>
        {run && <div className="actions">
          <Status status={run.status} />
          <button className="jump-output" onClick={jumpToOutput}>View results <ArrowDown size={15} aria-hidden="true" /></button>
        </div>}
      </div>
      {message && <p className={`notice ${connection === 'error' ? 'error' : ''}`} role={connection === 'error' ? 'alert' : 'status'}>
        {message} {connection === 'error' && <button onClick={refresh}>Reconnect</button>}
      </p>}
      {!run && !message && <p className="panel loading-state" role="status"><LoaderCircle className="spinner" aria-hidden="true" /> Loading run…</p>}
      {run && (
        <>
          <section className="panel founder-input">
            <h2>Founder input</h2>
            <p>{run.input.problem}</p>
            {(run.input.domain || run.input.geography) && <p className="muted">{[run.input.domain, run.input.geography].filter(Boolean).join(' · ')}</p>}
            {run.status === 'failed' && <p className="notice error" role="alert">This run ended before any results could be verified.</p>}
            {run.status === 'partial' && <p className="notice">Some results are incomplete or have limited evidence. Review the agent warnings.</p>}
            {run.status === 'archived' && <p className="notice">This run was saved before the current workflow.</p>}
            {run.status === 'interrupted' && <div className="notice">
              <p>The workflow stopped before completion. You can continue from its saved checkpoint.</p>
              <button disabled={resuming} onClick={resume}>Resume run</button>
              {resumeError && <p role="alert">{resumeError}</p>}
            </div>}
          </section>
          {run.review && <FounderReview key={run.review.id} review={run.review} client={client} runId={runId} refresh={refresh} />}
          <div className="run-grid">
            <AgentProgressTracker steps={run.steps} selected={selected} select={(id) => {
              select(id)
              jumpToOutput()
            }} />
            <div>
              <OutputSection steps={run.steps} selected={selected} select={select} headingRef={outputHeading} />
              {exportable && <Exports client={client} runId={runId} />}
            </div>
          </div>
        </>
      )}
    </>
  )
}

const exportLabels = { markdown: 'Markdown', pdf: 'PDF', pptx: 'PowerPoint' }

function Exports({ client, runId }) {
  const pending = useRef(null)
  const lastUrl = useRef(null)
  const [state, setState] = useState({})
  useEffect(() => () => {
    pending.current?.abort()
    if (lastUrl.current) URL.revokeObjectURL(lastUrl.current)
  }, [])

  async function download(format) {
    if (pending.current) return
    const request = new AbortController()
    pending.current = request
    const label = exportLabels[format]
    setState({ busy: true, message: `Preparing ${label}…` })
    try {
      const { blob, filename } = await client.downloadExport(runId, format, { signal: request.signal })
      if (request.signal.aborted) return
      const url = URL.createObjectURL(blob)
      if (lastUrl.current) URL.revokeObjectURL(lastUrl.current)
      lastUrl.current = url
      setState({ url, filename })
      startDownload(url, filename)
    } catch (error) {
      if (!request.signal.aborted) setState((state) => ({ ...state, busy: false, error: error.message }))
    } finally {
      pending.current = null
    }
  }

  return <section className="panel exports" aria-labelledby="exports-heading">
    <h2 id="exports-heading"><Download size={18} aria-hidden="true" /> Export plan</h2>
    <div className="actions">
      {Object.entries(exportLabels).map(([format, label]) => (
        <button key={format} disabled={state.busy} onClick={() => download(format)}>{label}</button>
      ))}
    </div>
    {state.message && <p role="status">{state.message}</p>}
    {state.error && <p role="alert">{state.error}</p>}
    {state.url && <p><a href={state.url} download={state.filename}>Save {state.filename}</a></p>}
  </section>
}
