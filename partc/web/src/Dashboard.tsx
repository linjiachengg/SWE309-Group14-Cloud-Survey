import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import {
  ArrowLeft, ArrowRight, CalendarDays, ChartColumn, Check, ChevronDown, ChevronRight, CircleCheck, Copy, Database, Download,
  LockKeyhole, RefreshCw, Search, X,
} from 'lucide-react'
import { Brand, CourseInfo, Eyebrow, Face } from './Brand'
import { ratings } from './api'
import { detail, overview, prepareExport, responsePage, saveFile, StaffError } from './adminApi'
import type { Detail, Manifest, Overview } from './adminApi'
import './dashboard.css'

const timeZone = 'Asia/Kuala_Lumpur'
const dateLabel = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone })
const timeLabel = new Intl.DateTimeFormat('en-GB', { timeStyle: 'medium', timeZone })
const businessDay = new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: '2-digit', day: '2-digit', timeZone })
const percentage = new Intl.NumberFormat('en-GB', { style: 'percent', maximumFractionDigits: 1 })
const percent = (value: number, total: number) => total ? percentage.format(value / total) : '—'
const formatDay = (day: string) => dateLabel.format(new Date(day + 'T00:00:00Z'))

function Panel({ title, close, children, drawer }: { drawer?: boolean, title: string, close: () => void, children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const node = dialog.current!
    node.showModal()
    return () => node.close()
  }, [])
  return (
    <dialog className={drawer ? 'staff-dialog staff-drawer' : 'staff-dialog'} ref={dialog}
      onClick={event => {
        if (drawer && event.target === event.currentTarget &&
            event.clientX < event.currentTarget.getBoundingClientRect().left) close()
      }} aria-labelledby="panel-title" onCancel={close}>
      <div className="staff-dialog-title">
        <h2 id="panel-title">{title}</h2>
        <button type="button" aria-label="Close" onClick={close}><X size={20} /></button>
      </div>
      {children}
    </dialog>
  )
}

function DatePicker({ day, apply, close }: { day: string, apply: (value: string) => void, close: () => void }) {
  const [input, setInput] = useState(day)
  const [invalid, setInvalid] = useState(false)
  const today = businessDay.format(new Date())
  const yesterday = businessDay.format(new Date(Date.now() - 86400000))

  function submit(event: FormEvent) {
    event.preventDefault()
    const date = new Date(input + 'T00:00:00Z')
    if (!/^\d{4}-\d{2}-\d{2}$/.test(input) || input < '2000-01-01' || input > today ||
        !Number.isFinite(date.getTime()) || businessDay.format(date) !== input) {
      setInvalid(true)
      return
    }
    apply(input)
  }

  return (
    <Panel title="Business date" close={close}>
      <form onSubmit={submit} noValidate>
        <label htmlFor="business-date">Date (YYYY-MM-DD)</label>
        <input id="business-date" value={input} autoComplete="off" autoFocus
          aria-invalid={invalid} aria-describedby="date-help"
          onChange={event => { setInput(event.target.value); setInvalid(false) }} />
        <p id="date-help" role={invalid ? 'alert' : undefined} className={invalid ? 'staff-error' : 'staff-note'}>
          {invalid ? 'Enter a valid date from 2000-01-01 through ' + today + '.' : 'All dates use Malaysia time (MYT).'}
        </p>
        <div className="staff-date-options">
          <button type="button" onClick={() => apply(yesterday)}>Yesterday</button>
          <button type="button" onClick={() => apply(today)}>Today</button>
          <button className="staff-primary" type="submit">Apply</button>
        </div>
      </form>
    </Panel>
  )
}

function CopyButton({ value, label }: { value: string, label: string }) {
  const [status, setStatus] = useState('')
  useEffect(() => {
    if (!status) return
    const timer = setTimeout(() => setStatus(''), 3000)
    return () => clearTimeout(timer)
  }, [status])
  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      setStatus('Copied')
    } catch { setStatus('Select the text to copy it.') }
  }
  return <div className="staff-copy">
    <button type="button" className="staff-outline" onClick={copy}>
      {status === 'Copied' ? <Check size={18} /> : <Copy size={18} />}{label}
    </button>
    <span role="status">{status}</span>
  </div>
}

function RecordDetails({ item, day, close }: { item: Detail, day: string, close: () => void }) {
  const timestamp = new Date(item.created_at_utc)
  return (
    <Panel title="Response details" close={close} drawer>
      <div className="staff-found"><CircleCheck size={21} />Response found</div>
      <div className="staff-rating" data-tone={item.rating}>
        <Face value={item.rating} />
        <span>Rating</span><strong>{item.rating}</strong>
      </div>
      {item.business_date !== day && <p className="staff-notice">Outside the selected day.</p>}
      <dl>
        <dt>Response ID</dt>
        <dd><span className="staff-code">{item.response_id}</span><CopyButton value={item.response_id} label="Copy ID" /></dd>
        <dt>Submitted (MYT)</dt>
        <dd>{dateLabel.format(timestamp)}, {timeLabel.format(timestamp)}</dd>
        <dt>Submitted (UTC)</dt>
        <dd>{item.created_at_utc.replace('T', ' ').replace('Z', '')}</dd>
        <dt>Business date</dt><dd>{formatDay(item.business_date)}</dd>
      </dl>
    </Panel>
  )
}

function Counter({ value }: { value: number }) {
  const [display, setDisplay] = useState(0)
  const previous = useRef(0)
  useLayoutEffect(() => {
    const start = previous.current
    if (start === value || matchMedia('(prefers-reduced-motion: reduce)').matches) {
      previous.current = value
      setDisplay(value)
      return
    }
    const begin = performance.now()
    let frame: number
    function step(now: number) {
      const t = Math.max(0, Math.min(1, (now - begin) / 540))
      previous.current = Math.round(value + (start - value) * (1 - t) ** 3)
      setDisplay(previous.current)
      if (t < 1) frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [value])
  return <><strong aria-hidden="true">{display}</strong><span className="staff-sr">{value}</span></>
}

function Summary({ data, previous }: { data: Overview, previous: Overview | null }) {
  const { counts, total } = data
  const cards = [
    { name: 'Total responses', value: total, before: previous?.total, icon: <Database aria-hidden="true" /> },
    ...ratings.map(rating => ({
      name: rating, value: counts[rating], before: previous?.counts[rating], icon: <Face value={rating} />,
    })),
  ]
  return (
    <section className="staff-summary" aria-label="Daily totals">
      {cards.map(({ name, value, before, icon }, index) => {
        const delta = value - (before ?? value)
        return <div className="staff-stat" key={name} data-tone={name} data-changed={delta > 0} data-large={value > 9999}>
          <div className="staff-stat-top">{name}{icon}</div>
          <div className="staff-amount">
            <Counter value={value} />
            {index > 0 && <span className="staff-percent">{percent(value, total)}</span>}
            {delta > 0 && <small>+{delta}</small>}
          </div>
        </div>
      })}
      <div className="staff-distribution">
        <h2>Rating distribution</h2>
        <div className="staff-bar" aria-hidden="true">
          {ratings.filter(rating => counts[rating] > 0).map(rating => (
            <div key={rating} data-tone={rating} style={{ flexGrow: counts[rating] }} />
          ))}
        </div>
      </div>
    </section>
  )
}

function ExportStatus({ file, close }: { file: Manifest, close: () => void }) {
  function saveManifest() {
    const json = new Blob([JSON.stringify(file, null, 2) + '\n'], { type: 'application/json' })
    saveFile(file.filename.replace(/\.csv$/, '.json'), json)
  }
  return (
    <section className="staff-export-info" aria-label="Export details">
      <div className="staff-export-title">
        <h2><CircleCheck /><span role="status">CSV verified</span></h2>
        <button onClick={close} aria-label="Dismiss export details"><X size={21} /></button>
      </div>
      <p className="staff-code">{file.filename}</p>
      <p>{formatDay(file.business_date)} · {file.total} {file.total === 1 ? 'response' : 'responses'} · {file.bytes} bytes</p>
      <p className="staff-digest">SHA-256 <span className="staff-code">{file.sha256}</span></p>
      <div className="staff-export-actions">
        <button className="staff-outline" onClick={saveManifest}><Download size={18} />Save verification file</button>
        <CopyButton label="Copy checksum" value={file.sha256} />
      </div>
    </section>
  )
}

interface Session {
  key: string
  initial: Overview
}

function Login({ unlock, message }: { unlock: (session: Session) => void, message: string }) {
  const [error, setError] = useState(message)
  const [busy, setBusy] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])

  async function signIn(event: FormEvent) {
    event.preventDefault()
    if (pending.current) return
    const key = field.current!.value.trim()
    field.current!.value = ''
    if (!key) {
      setError('Enter your access key.')
      field.current!.focus()
      return
    }
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setError('')
    try {
      const initial = await overview(key, '', controller.signal)
      if (!controller.signal.aborted) unlock({ key, initial })
    } catch (problem) {
      setError(problem instanceof StaffError ? problem.message : 'Responses are unavailable. Try again.')
      field.current?.focus()
    } finally {
      pending.current = null
      setBusy(false)
    }
  }

  return (
    <main className="staff-login">
      <section className="staff-intro">
        <Eyebrow>Administration portal</Eyebrow>
        <h1>Customer<br /><span>feedback.</span></h1>
        <p>Review customer ratings, find individual responses and export daily reports.</p>
        <ul>
          <li><ChartColumn />Rating analytics</li>
          <li><Search />Response lookup</li>
          <li><Download />CSV export</li>
        </ul>
      </section>
      <form noValidate onSubmit={signIn} aria-busy={busy}>
        <div className="staff-key-icon"><LockKeyhole size={32} aria-hidden="true" /></div>
        <h2>Staff access</h2>
        <p className="staff-note">Enter your access key to open the dashboard.</p>
        <label htmlFor="staff-key">Access key</label>
        <input id="staff-key" ref={field} type="password" autoComplete="off" autoFocus
          readOnly={busy} aria-describedby={error ? 'staff-key-error' : undefined} />
        {error && <p role="alert" id="staff-key-error" className="staff-error">{error}</p>}
        <button type="submit" className="staff-primary" disabled={busy}>
          {busy ? 'Checking…' : 'Unlock'}<ArrowRight size={21} />
        </button>
      </form>
    </main>
  )
}

type Action = 'day' | 'page' | 'search' | 'export'

function Workspace({ session, lock }: { session: Session, lock: (reason?: string) => void }) {
  const [day, setDay] = useState(session.initial.business_date)
  const [data, setData] = useState<Overview | null>(session.initial)
  const [stale, setStale] = useState(false)
  const [busy, setBusy] = useState<Action | null>(null)
  const [error, setError] = useState('')
  const [searchError, setSearchError] = useState('')
  const [manifest, setManifest] = useState<Manifest | null>(null)
  const [selected, setSelected] = useState<Detail | null>(null)
  const [picker, setPicker] = useState(false)
  const [previous, setPrevious] = useState<Overview | null>(null)
  const [matched, setMatched] = useState('')
  useEffect(() => {
    if (!previous) return
    const timer = setTimeout(() => setPrevious(null), 4500)
    return () => clearTimeout(timer)
  }, [previous])
  const search = useRef<HTMLInputElement>(null)
  const pending = useRef<AbortController | null>(null)
  const { key } = session
  const page = data?.responses

  useEffect(() => {
    const idle = 15 * 60_000
    let deadline = Date.now() + idle
    let timer: number
    const expire = () => lock('Your session timed out. Enter your access key to continue.')
    const reset = () => {
      if (Date.now() >= deadline) return expire()
      deadline = Date.now() + idle
      window.clearTimeout(timer)
      timer = window.setTimeout(expire, idle)
    }
    const check = () => { if (Date.now() >= deadline) expire() }
    const leave = () => lock()
    const actions = ['pointerdown', 'keydown', 'wheel', 'touchstart']
    actions.forEach(type => window.addEventListener(type, reset))
    document.addEventListener('visibilitychange', check)
    window.addEventListener('pagehide', leave)
    reset()
    return () => {
      pending.current?.abort()
      window.clearTimeout(timer)
      actions.forEach(type => window.removeEventListener(type, reset))
      document.removeEventListener('visibilitychange', check)
      window.removeEventListener('pagehide', leave)
    }
  }, [lock])

  // A new date invalidates every pending action, including a late download.
  async function run<T>(action: Action, read: (signal: AbortSignal) => Promise<T>,
    apply: (value: T) => void, errorMessage?: string) {
    pending.current?.abort()
    const controller = new AbortController()
    pending.current = controller
    setBusy(action)
    setSearchError('')
    if (!stale || action === 'day') setError('')
    try {
      const result = await read(controller.signal)
      if (!controller.signal.aborted) apply(result)
    } catch (problem) {
      if (controller.signal.aborted) return
      const failure = problem instanceof StaffError ? problem : null
      if (failure?.status === 401) return lock('Check your access key.')
      if (action === 'day' || failure?.status === 409) {
        setStale(true)
        setError(failure?.status === 409 ? failure.message : errorMessage ?? 'Responses are unavailable. Try again.')
      } else if (action === 'search') {
        setSearchError(failure?.message ?? 'Responses are unavailable. Try again.')
      } else {
        setError(failure?.message ?? 'Unable to complete this request. Try again.')
      }
    } finally {
      if (!controller.signal.aborted) {
        pending.current = null
        setBusy(null)
      }
    }
  }

  function refresh(target: string) {
    setPicker(false)
    setManifest(null)
    setPrevious(null)
    setMatched('')
    if (target !== day) {
      setData(null)
      setDay(target)
    }
    void run('day', signal => overview(key, target, signal), result => {
      if (data && data.business_date === result.business_date &&
          data.snapshot.split('.')[0] === result.snapshot.split('.')[0]) setPrevious(data)
      setData(result)
      setStale(false)
    }, target === day && data ? 'Last update failed.' : undefined)
  }

  function lookup(raw: string) {
    const id = raw.trim().toUpperCase()
    setMatched('')
    if (!/^R-[0-9A-F]{16}$/.test(id)) {
      setSearchError('Enter R- followed by 16 uppercase hexadecimal characters.')
      return
    }
    void run('search', signal => detail(key, id, signal), item => {
      setSelected(item)
      setMatched(item.response_id)
    })
  }

  function goTo(number: number) {
    if (data) void run('page', signal => responsePage(key, data, number, signal),
      responses => setData({ ...data, responses }))
  }

  function download() {
    if (!data || stale || busy) return
    setManifest(null)
    void run('export', signal => prepareExport(key, data, signal), file => {
      saveFile(file.manifest.filename, file.csv)
      setManifest(file.manifest)
    })
  }

  const added = data && previous ? data.total - previous.total : 0
  const snapshot = data && new Date(data.as_of_utc)
  const first = page ? (page.page - 1) * page.page_size : 0
  const dateTitle = formatDay(day)

  return (
    <main className="staff-main" aria-busy={Boolean(busy)}>
      <div className="staff-top">
        <div>
          <h1>Customer <span>satisfaction</span></h1>
          <p className="staff-snapshot" aria-live="polite">
            {snapshot && <>Database snapshot<span>/</span><time dateTime={snapshot.toISOString()}>
              {dateLabel.format(snapshot)}, {timeLabel.format(snapshot)} MYT
            </time></>}
            {!data && (busy ? 'Loading responses…' : 'Snapshot unavailable')}
            {previous && <b>{added > 0 ? added + (added === 1 ? ' new response' : ' new responses') : 'Updated'}</b>}
          </p>
        </div>
        <div className="staff-toolbar">
          <button className="staff-outline" aria-label={'Business date, ' + dateTitle} aria-haspopup="dialog"
            onClick={() => setPicker(true)}>
            <CalendarDays size={20} />{dateTitle}<ChevronDown size={20} />
          </button>
          <button className="staff-outline" aria-label="Refresh" title="Refresh" disabled={Boolean(busy)}
            onClick={() => refresh(day)}><RefreshCw size={19} className={busy === 'day' ? 'staff-spin' : ''} />Refresh</button>
          <button className="staff-primary" onClick={download} disabled={!data || stale || Boolean(busy)}
            title={'Export all responses for ' + dateTitle + '.'}>
            <Download size={20} />{busy === 'export' ? 'Exporting…' : 'Export CSV'}
          </button>
        </div>
      </div>
      {picker && <DatePicker day={day} apply={refresh} close={() => setPicker(false)} />}
      {error && <p className="staff-error" role="alert">{error}</p>}
      {manifest && <ExportStatus file={manifest} close={() => setManifest(null)} />}
      {busy === 'day' && !data && <div className="staff-skeleton" aria-hidden="true" />}
      {data && page && <>
        <Summary key={day} data={data} previous={previous} />
        <section className="staff-list" aria-labelledby="responses-title">
          <div className="staff-list-top">
            <h2 id="responses-title">Responses</h2>
            <form className="staff-search" noValidate onSubmit={event => {
              event.preventDefault()
              search.current?.focus()
              if (!busy) lookup(search.current!.value)
            }}>
              <Search size={20} aria-hidden="true" />
              <input ref={search} aria-label="Find by response ID" placeholder="Find by response ID"
                autoComplete="off" spellCheck={false} onChange={() => { setSearchError(''); setMatched('') }}
                aria-describedby={searchError ? 'search-error' : undefined} />
              <button disabled={Boolean(busy)}>Search</button>
            </form>
          </div>
          {searchError && <p className="staff-error" role="alert" id="search-error">{searchError}</p>}
          <table>
            <thead>
              <tr><th>Response ID</th><th>Rating</th><th>Time (MYT)</th><th><span className="staff-sr">Details</span></th></tr>
            </thead>
            <tbody>
              {page.items.map(item => (
                <tr key={item.response_id} data-match={item.response_id === matched}
                  data-new={added > 0 && page.page === 1 && previous?.responses.page === 1 &&
                    !previous.responses.items.some(row => row.response_id === item.response_id)}
                  onClick={event => {
                  if (busy) return
                  event.currentTarget.querySelector('button')?.focus({ preventScroll: true })
                  lookup(item.response_id)
                }}>
                  <td className="staff-code">{item.response_id}</td>
                  <td><span className="staff-badge" data-tone={item.rating}>{item.rating}</span></td>
                  <td className="staff-code"><time dateTime={item.created_at_utc}>{timeLabel.format(new Date(item.created_at_utc))}</time></td>
                  <td><button aria-label={'View ' + item.response_id} aria-haspopup="dialog"
                    aria-disabled={Boolean(busy)}><ChevronRight size={21} /></button></td>
                </tr>
              ))}
            </tbody>
          </table>
          {!page.total && <p className="staff-empty">No responses for this day.</p>}
          {page.total > 0 && <nav className="staff-pagination" aria-label="Responses">
            <span aria-live="polite">{first + 1}–{first + page.items.length} of {page.total}</span>
            {first > 0 && <button disabled={Boolean(busy) || stale} onClick={() => goTo(page.page - 1)}>
              <ArrowLeft size={20} />Previous
            </button>}
            {first + page.items.length < page.total && <button className="staff-next" disabled={Boolean(busy) || stale} onClick={() => goTo(page.page + 1)}>
              Next<ArrowRight size={22} />
            </button>}
          </nav>}
        </section>
      </>}
      {selected && <RecordDetails item={selected} day={day} close={() => setSelected(null)} />}
    </main>
  )
}

export default function Dashboard() {
  const [session, setSession] = useState<Session | null>(null)
  const [message, setMessage] = useState('')
  const [menu, setMenu] = useState(false)
  const lock = useCallback((reason = '') => {
    setMenu(false)
    setMessage(reason)
    setSession(null)
  }, [])

  return (
    <div className={session ? 'staff' : 'staff staff-locked'}>
      <header className="staff-header">
        <div>
          <Brand />
          {session ? <span className="staff-tag">Feedback dashboard</span> : <CourseInfo />}
          {session && <div className="staff-menu"
            onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setMenu(false) }}
            onKeyDown={event => {
              if (event.key === 'Escape') {
                setMenu(false)
                event.currentTarget.querySelector('button')?.focus()
              }
            }}>
            <button aria-expanded={menu} onClick={() => setMenu(!menu)}><LockKeyhole size={19} />Staff access</button>
            {menu && <button className="staff-lock" onClick={() => lock()}>Lock</button>}
          </div>}
        </div>
      </header>
      {session ? <Workspace session={session} lock={lock} /> : <Login unlock={setSession} message={message} />}
      {!session && <footer className="staff-footer"><span>Company A Sdn. Bhd.</span><span>Restricted access</span></footer>}
    </div>
  )
}
