import type { ReactNode } from 'react'
import { ratings, type Rating } from './api'
import mark from './assets/mark.svg'

export function Brand() {
  return <span className="company-brand"><img src={mark} width="37" height="32" alt="" />Company A</span>
}

export function Eyebrow({ children }: { children: ReactNode }) {
  return <div className="eyebrow">
    <svg width="27" height="26" viewBox="0 0 27 26" aria-hidden="true" fill="currentColor">
      {[8, 18, 26, 14, 6].map((h, i) => <rect key={i} x={i * 6} y={(26-h)/2} width="3" height={h} rx="1"/>)}
    </svg>
    {children}
  </div>
}

// Trace the nine ripples in the D design. Each rating has a different silhouette.
function ripples(lobes: number) {
  return Array.from({ length: 9 }, (_, ring) => {
    const points = Array.from({ length: 200 }, (_, step) => {
      const angle = Math.PI * step / 100
      const radius = 45 + ring * 1.8 + (3 + ring * .57) * Math.cos(angle * lobes + .16 * ring)
      return [(Math.cos(angle)*radius).toFixed(2), (Math.sin(angle)*radius).toFixed(2)].join(',')
    })
    return <polygon key={ring} points={points.join(' ')} opacity={.32 + .07 * ring} />
  })
}
const contours = [ripples(8), ripples(6), ripples(4)]

export function Face({ value }: { value: Rating }) {
  const i = ratings.indexOf(value)
  return <svg aria-hidden="true" viewBox="-70 -70 140 140" className={'face face-' + value} fill="none" stroke="currentColor" strokeWidth="1.24">
    <g className="ripples">{contours[i]}</g>
    <path d="M-16 -10v7 M16 -10v7" strokeLinecap="round" strokeWidth="5.2" />
    <path d={'M-17 13Q0 ' + [35, 13, -5][i] + ' 17 13'} strokeLinecap="round" strokeWidth="4.4" />
  </svg>
}

export function CourseInfo() {
  return <div className="course-info">
    <span className="course-meta">SWE309 <span>/</span> Part C <span>/</span> Group 14</span>
    <span>Introduction of Cloud Computing</span>
  </div>
}

export function PublicLayout({ homeFooter, children }: { homeFooter?: ReactNode; children: ReactNode }) {
  const home = !!homeFooter
  return <div className={'public-shell ' + (home ? 'landing' : 'survey-shell')}>
    <header>
      <a href="/" aria-label="Company A home"><Brand /></a>
      <CourseInfo />
    </header>
    {children}
    <footer>{homeFooter ?? <>
      <span>Company A Sdn. Bhd.</span>
      <span>No name or email required.</span>
    </>}</footer>
  </div>
}
