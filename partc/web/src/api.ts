export const ratings = ['Good', 'OK', 'Poor'] as const
export type Rating = typeof ratings[number]
type Pending = { kind: 'pending'; rating: Rating; submission_key: string }
type Receipt = { kind: 'saved'; rating: Rating; response_id: string }
type Invalid = { kind: 'conflict' | 'corrupt' | 'blocked' }
type State = Pending | Receipt | Invalid | null
const slot = 'company-a.feedback.v1'
const keyPattern = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const idPattern = /^R-[A-F0-9]{16}$/

export function readSurvey(): State {
  let raw
  try { raw = sessionStorage.getItem(slot) } catch { return { kind: 'blocked' } }
  if (raw === null) return null
  try {
    const item = JSON.parse(raw)
    if (item.kind === 'conflict') return { kind: 'conflict' }
    if (ratings.includes(item.rating)) {
      if (item.kind === 'pending' && keyPattern.test(item.submission_key)) return item
      if (item.kind === 'saved' && idPattern.test(item.response_id)) return item
    }
  } catch { /* Never silently replace an unreadable pending submission. */ }
  return { kind: 'corrupt' }
}

export function saveSurvey(state: State) {
  try {
    const value = state ? JSON.stringify(state) : null
    if (value === null) sessionStorage.removeItem(slot)
    else sessionStorage.setItem(slot, value)
    return sessionStorage.getItem(slot) === value
  } catch { return false }
}

export function beginSurvey() {
  if (readSurvey()?.kind === 'saved') saveSurvey(null)
}

export function newIntent(rating: Rating): Pending {
  return { kind: 'pending', rating, submission_key: crypto.randomUUID() }
}

export async function submit({ rating, submission_key }: Pending): Promise<Receipt | 'invalid' | 'conflict' | 'unknown'> {
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), 8000)
  try {
    const response = await fetch('/api/v1/responses', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ rating, submission_key }), signal: controller.signal,
    })
    const result = await response.json()
    if (response.status === 409 && result.error?.code === 'key_conflict') return 'conflict'
    if (response.status === 422 && result.error) return 'invalid'
    if ((response.status === 201 || response.status === 200) &&
        result.rating === rating && idPattern.test(result.response_id) &&
        result.replayed === (response.status === 200) && Number.isFinite(Date.parse(result.created_at_utc))) {
      return { kind: 'saved', rating, response_id: result.response_id }
    }
    return 'unknown'
  } catch {
    return 'unknown'
  } finally {
    window.clearTimeout(timeout)
  }
}
