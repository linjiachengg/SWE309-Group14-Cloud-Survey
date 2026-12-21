import { ratings, type Rating } from './api'

export interface ResponseRow {
  response_id: string
  rating: Rating
  created_at_utc: string
}

interface Page {
  page: number
  page_size: number
  total: number
  items: ResponseRow[]
}

interface Snapshot {
  business_date: string
  snapshot: string
}

export interface Overview extends Snapshot {
  as_of_utc: string
  counts: Record<Rating, number>
  total: number
  responses: Page
}

export type Detail = ResponseRow & { business_date: string }
export type Manifest = Omit<Overview, 'responses'> & {
  filename: string
  bytes: number
  sha256: string
}

export class StaffError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request(key: string, path: string, signal: AbortSignal) {
  const response = await fetch('/api/v1/admin/' + path, {
    headers: { Authorization: 'Bearer ' + key },
    signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]),
    cache: 'no-store',
    redirect: 'error',
  })
  if (!response.ok) {
    const messages: Record<number, string> = {
      401: 'Check your access key.',
      403: 'Staff access is restricted.',
      404: 'No response found.',
      409: 'Refresh to load a new snapshot.',
      422: 'Check your request and try again.',
    }
    throw new StaffError(response.status, messages[response.status] ?? 'Responses are unavailable. Try again.')
  }
  return response
}

export async function overview(key: string, day: string, signal: AbortSignal): Promise<Overview> {
  const path = day ? 'overview?date=' + day : 'overview'
  const data: Overview = await (await request(key, path, signal)).json()
  if ((day && data.business_date !== day) || data.responses.total !== data.total ||
      ratings.reduce((sum, rating) => sum + data.counts[rating], 0) !== data.total) {
    throw new StaffError(409, 'Refresh to load a new snapshot.')
  }
  return data
}

function query({ business_date, snapshot }: Snapshot) {
  return new URLSearchParams({ date: business_date, snapshot })
}

export async function responsePage(key: string, current: Overview, page: number, signal: AbortSignal) {
  const params = query(current)
  params.set('page', String(page))
  const result: Page & Snapshot = await (await request(key, 'responses?' + params, signal)).json()
  if (result.snapshot !== current.snapshot || result.business_date !== current.business_date ||
      result.page !== page || result.total !== current.total) {
    throw new StaffError(409, 'Refresh to load a new snapshot.')
  }
  return result
}

export async function detail(key: string, id: string, signal: AbortSignal): Promise<Detail> {
  return (await request(key, 'responses/' + encodeURIComponent(id), signal)).json()
}

export function saveFile(filename: string, blob: Blob) {
  const link = document.createElement('a')
  link.download = filename
  link.href = URL.createObjectURL(blob)
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(link.href), 30_000)
}

export async function prepareExport(key: string, current: Overview, signal: AbortSignal) {
  const response = await request(key, 'export.csv?' + query(current), signal)
  const { business_date, snapshot, as_of_utc, counts, total } = current
  const data = await response.arrayBuffer()
  const digest = await crypto.subtle.digest('SHA-256', data)
  const sha256 = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('')
  const [tag, , watermark] = snapshot.split('.')
  const filename = 'responses_' + business_date + '_' + tag + '_' + watermark + '.csv'
  if (response.headers.get('X-Snapshot') !== snapshot ||
      response.headers.get('X-Row-Count') !== String(total) ||
      response.headers.get('X-CSV-SHA256') !== sha256 ||
      !response.headers.get('Content-Disposition')?.includes(filename)) {
    throw new StaffError(409, 'The file does not match this snapshot. Refresh and try again.')
  }
  const manifest: Manifest = {
    filename, business_date, snapshot, as_of_utc, counts, total, bytes: data.byteLength, sha256,
  }
  return { csv: new Blob([data], { type: 'text/csv;charset=utf-8' }), manifest }
}
