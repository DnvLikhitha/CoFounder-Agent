import { Check, Copy } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

export function CopyButton({ value, label = 'Copy result' }) {
  const [feedback, setFeedback] = useState(null)
  const pending = useRef(false)

  useEffect(() => {
    if (!feedback) return
    const timer = setTimeout(() => setFeedback(null), 2500)
    return () => clearTimeout(timer)
  }, [feedback])

  async function copy() {
    if (pending.current) return
    pending.current = true
    setFeedback(null)
    try {
      await navigator.clipboard.writeText(value)
      setFeedback({ copied: true, message: 'Copied to clipboard' })
    } catch {
      setFeedback({ copied: false, message: 'Could not copy automatically. Select and copy the text instead.' })
    } finally {
      pending.current = false
    }
  }
  return <div className="copy-control">
    <button type="button" className="copy-button" onClick={copy}>
      {feedback?.copied ? <Check size={16} aria-hidden="true" /> : <Copy size={16} aria-hidden="true" />}
      {label}
    </button>
    <span role="status">{feedback?.message}</span>
  </div>
}
