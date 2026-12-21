import { useRef, type MouseEvent } from 'react'
import { ArrowRight, ArrowUpRight, ChartColumn, Cloud, CodeXml, Database, X } from 'lucide-react'
import { PublicLayout, Eyebrow } from './Brand'
import { beginSurvey } from './api'
import signal from './assets/signal.png'
import './home.css'

const technologies = [
  { icon: CodeXml, role: 'Application', name: 'FastAPI', description: 'Accepts Good, OK or Poor and returns a unique response ID.' },
  { icon: Database, role: 'Database', name: 'SQLite', description: 'Keeps responses after a restart and lets staff look them up by ID.' },
  { icon: Cloud, role: 'Shared storage', name: 'XMDrive', description: 'Staff upload a daily CSV and download the shared copy for analysis.' },
  { icon: ChartColumn, role: 'Processing', name: 'PySpark', description: 'A local batch job checks the file, removes duplicates and counts each rating.' },
]

function TechnologyBar() {
  return <ul className="technology-bar" aria-label="Project technologies">
    {technologies.map(({ icon: Icon, role, name }) =>
      <li key={name}>
        <Icon aria-hidden="true" />
        <div><span>{role}</span><strong>{name}</strong></div>
      </li>
    )}
  </ul>
}

function ProjectOverview() {
  const panel = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  return <>
    <button ref={trigger} type="button" className="overview-link" aria-haspopup="dialog"
      onClick={() => panel.current?.showModal()}>
      Project overview <ArrowUpRight size={20} aria-hidden="true" />
    </button>
    <dialog ref={panel} className="overview-panel" aria-labelledby="overview-title"
      onClose={() => trigger.current?.focus({ preventScroll: true })}
      onClick={event => { if (event.target === event.currentTarget) event.currentTarget.close() }}>
      <div className="overview-content">
        <div className="overview-top">
          <span>SWE309 / Part C / Group 14</span>
          <button type="button" aria-label="Close overview" onClick={() => panel.current?.close()}>
            <X aria-hidden="true" />
          </button>
        </div>
        <h2 id="overview-title">Project overview</h2>
        <p>Company A Sdn. Bhd. · Kuala Lumpur, Malaysia</p>
        <h3>Local survey and daily report</h3>
        <ol>
          {technologies.map(({ icon: Icon, name, description }) =>
            <li key={name}>
              <Icon aria-hidden="true" />
              <div><strong>{name}</strong><p>{description}</p></div>
            </li>
          )}
        </ol>
        <section>
          <h3>Proposed Google Cloud deployment</h3>
          <p>Cloud Run would host the app in Singapore. Cloud SQL would store responses, and Cloud Scheduler would trigger a daily job to write reports to Cloud Storage.</p>
        </section>
      </div>
    </dialog>
  </>
}

function startSurvey(event: MouseEvent<HTMLAnchorElement>) {
  beginSurvey()
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey ||
      matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const { href } = event.currentTarget
  const intro = event.currentTarget.closest('main')
  if (!intro?.animate) return
  event.preventDefault()
  if (intro.getAnimations().some(animation => animation.id === 'start-survey')) return
  const fade = intro.animate({opacity: [1, 0]}, {id: 'start-survey', duration: 160, easing: 'ease-out', fill: 'forwards'})
  fade.onfinish = () => {
    location.assign(href)
    window.setTimeout(() => fade.cancel(), 500)
  }
}

export default function Home() {
  return <PublicLayout homeFooter={<TechnologyBar />}>
    <main className="intro">
      <div className="intro-copy">
        <Eyebrow>Customer satisfaction survey</Eyebrow>
        <h1>Rate your<br/><span>experience.</span></h1>
        <p className="wide-copy">Your feedback helps us improve our service across Malaysia and Southeast Asia.</p>
        <p className="small-copy">We use feedback from customers across Malaysia and Southeast Asia to understand how we can improve our service.</p>
        <div className="intro-actions">
          <a href="/survey" className="cta" onClick={startSurvey}>
            Start survey<ArrowRight aria-hidden="true" />
          </a>
          <ProjectOverview />
        </div>
      </div>
      <div className="signal"><img src={signal} alt="" fetchPriority="high" onError={e => {e.currentTarget.hidden = true}} /></div>
    </main>
  </PublicLayout>
}
