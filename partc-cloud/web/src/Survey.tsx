import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowRight, Check, Copy } from 'lucide-react'
import { Eyebrow, Face, PublicLayout } from './Brand'
import { newIntent, ratings, readSurvey, saveSurvey, submit, type Rating } from './api'

function Receipt({ rating, id }: { rating: Rating; id: string }) {
  const [hint, setHint] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { heading.current?.focus() }, [])
  useEffect(() => {
    if (hint !== 'ID copied.') return
    const timeout = setTimeout(() => setHint(''), 3000)
    return () => clearTimeout(timeout)
  }, [hint])
  async function copy() {
    try {
      await navigator.clipboard.writeText(id)
      setHint('ID copied.')
    } catch { setHint('Select the ID to copy it.') }
  }
  return <main className="receipt saved">
    <svg className="success-mark" viewBox="0 0 80 80" fill="none" stroke="currentColor" aria-hidden="true">
      <circle cx="40" cy="40" r="36" strokeWidth="2.5" pathLength="1" />
      <path d="M24 40l11 11 22-23" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round" pathLength="1" />
    </svg>
    <h1 tabIndex={-1} ref={heading}>Thank you!</h1>
    <p>Your rating has been saved.</p>
    <div className="receipt-details">
      <div className="receipt-rating">
        <Face value={rating} />
        <div>Your rating<strong>{rating}</strong></div>
      </div>
      <div className="receipt-id">Response ID<strong>{id}</strong></div>
      <button type="button" className="secondary" onClick={copy}>
        {hint === 'ID copied.' ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}Copy ID
      </button>
    </div>
    <div role="status" className="copy-message">{hint}</div>
    <a className="cta" href="/">Back to home<ArrowRight aria-hidden="true" /></a>
  </main>
}

function SurveyContent() {
  const [state, setState] = useState(readSurvey)
  const [choice, choose] = useState<Rating | null>(state?.kind === 'pending' ? state.rating : null)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const [confirming, setConfirming] = useState(false)
  const title = useRef<HTMLSpanElement>(null)
  const retry = useRef<HTMLButtonElement>(null)
  const latch = useRef(false)
  const pending = state?.kind === 'pending'
  useEffect(() => {
    if (pending && !sending) retry.current?.focus()
    else if (!state) title.current?.focus({ preventScroll: true })
  }, [pending, sending, state])

  function reset() {
    if (!saveSurvey(null)) {setState({kind:'blocked'}); return}
    choose(null)
    setState(null)
    setConfirming(false)
    setError('')
  }

  async function send(event: FormEvent) {
    event.preventDefault()
    if (!choice || latch.current) return
    latch.current = true
    const intent = pending ? state : newIntent(choice)
    if (!saveSurvey(intent)) {
      setState({kind:'blocked'})
      latch.current = false
      return
    }
    setSending(true)
    setError('')
    const result = await submit(intent)
    if (result === 'conflict') {
      saveSurvey({kind:'conflict'})
      setState({kind:'conflict'})
    } else if (result === 'invalid' && !pending) {
      reset()
      setError('Choose Good, OK or Poor.')
      requestAnimationFrame(() => document.querySelector<HTMLInputElement>('[name=rating]')?.focus())
    } else if (typeof result === 'string') {
      setState(intent)
      if (result === 'invalid') setError('We couldn’t verify this rating. Please contact support.')
    } else {
      saveSurvey(result)
      setState(result)
    }
    setSending(false)
    latch.current = false
  }

  if (state?.kind === 'saved') return <Receipt rating={state.rating} id={state.response_id} />
  if (state && state.kind !== 'pending') return <main className="receipt">
    <h1>Unable to continue</h1>
    <p role="alert">{state.kind === 'blocked' ? 'Allow site storage to submit your rating.' :
      state.kind === 'conflict' ? 'This submission conflicts with an earlier rating.' :
      'The previous submission could not be read. Please check with support before starting again.'}</p>
    {state.kind === 'blocked' ? <button className="secondary" onClick={() => location.reload()}>Try again</button> :
      confirming ? <div className="confirmation">
        <p>Starting again may create a separate response.</p>
        <button className="secondary" onClick={reset}>Confirm</button>
        <button className="secondary" onClick={() => setConfirming(false)}>Cancel</button>
      </div> : <button className="secondary" onClick={() => setConfirming(true)}>Start a new survey</button>}
  </main>

  return <main className="question">
    <Eyebrow>Customer satisfaction survey</Eyebrow>
    <span className="sending-status" role="status">{sending && 'Submitting…'}</span>
    <form onSubmit={send} aria-busy={sending} noValidate>
      <fieldset disabled={sending || pending} aria-describedby="instructions feedback">
        <legend>
          <span role="heading" aria-level={1} ref={title} tabIndex={-1}>How would you rate <em>Company A’s service?</em></span>
        </legend>
        <p id="instructions">Select one rating.</p>
        <div className="choices">
          {ratings.map(value => <label key={value} className={'choice choice-' + value}>
            <input type="radio" name="rating" value={value} checked={choice === value}
              onChange={() => { choose(value); setError('') }} />
            <Face value={value} />
            <span>{value}</span>
            <span className="tick" aria-hidden="true">{choice === value && <Check size={15} strokeWidth={2.7} />}</span>
          </label>)}
        </div>
      </fieldset>
      <div id="feedback" role="status">
        {error || (pending && !sending && <><strong>We couldn’t confirm your submission.</strong>
          <span>Try again with the same rating. We’ll check for an existing response first.</span></>)}
      </div>
      <button type="submit" className="cta" ref={retry} aria-busy={sending} disabled={!choice || sending}>
        {sending ? 'Submitting…' : pending ? 'Try again' : 'Submit rating'}{!sending && <ArrowRight aria-hidden="true" />}
      </button>
    </form>
  </main>
}

export default function Survey() {
  return <PublicLayout><SurveyContent /></PublicLayout>
}
