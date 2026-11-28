const labels = {
  pending: 'Waiting', running: 'Running', retrying: 'Retrying', awaiting_review: 'Pricing review',
  succeeded: 'Completed', partial: 'Partial results', failed: 'Failed', skipped: 'Skipped',
  interrupted: 'Interrupted', archived: 'Saved run',
}

export function Status({ status }) {
  return <span className={`status status-${status}`}>{labels[status] || status}</span>
}

export function AgentProgressTracker({ steps, select }) {
  const finished = steps.filter(({ status }) => ['succeeded', 'failed', 'skipped'].includes(status)).length
  return (
    <section className="panel progress" aria-labelledby="progress-heading">
      <h2 id="progress-heading">Agent progress</h2>
      <p className="muted">{finished} of {steps.length} agents finished</p>
      {steps.length > 0 && <progress aria-label="Agents finished" value={finished} max={steps.length} />}
      {Object.entries(Object.groupBy(steps, (step) => step.phase)).map(([phase, entries]) => (
        <div key={phase} className="phase">
          <h3>{phase}</h3>
          <ul className="steps">
            {entries.map((step) => (
              <li key={step.id}>
                <div className="step-row">
                  {step.content == null ? <span>{step.label}</span> :
                    <button className="step-link" onClick={() => select(step.id)}>{step.label}</button>}
                  <Status status={step.status} />
                </div>
                {step.content == null && step.warnings?.map((warning) => <p key={warning} className="muted">{warning}</p>)}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  )
}
