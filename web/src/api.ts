const API_BASE = import.meta.env.VITE_API_URL ?? '/api/v1'

let accessToken: string | null = null
let refreshInFlight: Promise<string | null> | null = null

export class ApiError extends Error {
  readonly status: number
  readonly code?: string

  constructor(message: string, status: number, code?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

export function setAccessToken(token: string | null) {
  accessToken = token
}

function csrfToken() {
  const cookie = document.cookie
    .split('; ')
    .find((part) => part.startsWith('__Host-csrf='))
  return cookie ? decodeURIComponent(cookie.slice('__Host-csrf='.length)) : ''
}

function refreshAccessToken() {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      const response = await fetch(`${API_BASE}/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'X-CSRF-Token': csrfToken() },
      })
      if (response.status === 401) {
        setAccessToken(null)
        return null
      }
      if (!response.ok) {
        const problem = (await response.json().catch(() => null)) as { detail?: string; title?: string } | null
        throw new ApiError(problem?.detail ?? problem?.title ?? `Session refresh failed (${response.status})`, response.status)
      }
      const result = (await response.json()) as { access_token: string }
      setAccessToken(result.access_token)
      return result.access_token
    })().finally(() => {
      refreshInFlight = null
    })
  }
  return refreshInFlight
}

export function restoreSession() {
  return refreshAccessToken()
}

export async function api<T>(
  path: string,
  init: RequestInit = {},
  retry = true,
): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)

  const isCookieAction = path === '/auth/refresh' || path === '/auth/logout'
  if (isCookieAction) headers.set('X-CSRF-Token', csrfToken())

  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: 'include',
  })

  if (response.status === 401 && retry && !path.startsWith('/auth/')) {
    if (await refreshAccessToken()) return api<T>(path, init, false)
    setAccessToken(null)
    window.dispatchEvent(new Event('gym:unauthorized'))
  }

  if (!response.ok) {
    const problem = (await response.json().catch(() => null)) as
      | { detail?: string; title?: string; code?: string }
      | null
    throw new ApiError(problem?.detail ?? problem?.title ?? `Request failed (${response.status})`, response.status, problem?.code)
  }

  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export function login(email: string, password: string) {
  return api<{ access_token: string }>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  })
}

export function register(input: {
  gym_name: string
  timezone: string
  owner_name: string
  email: string
  password: string
}) {
  return api<{ access_token: string; gym: Gym }>(
    '/auth/register',
    { method: 'POST', body: JSON.stringify(input) },
  )
}

export interface Gym {
  id: string
  name: string
  timezone: string
  role?: 'owner' | 'staff'
}

export interface Member {
  id: string
  first_name: string
  last_name: string
  email?: string | null
  phone?: string | null
  status: string
  last_check_in_at?: string | null
  membership_ends_on?: string | null
  portal_account_status?: 'active' | 'suspended' | 'removed' | null
  created_at?: string
}

export interface MemberPortalAccount {
  gym_id: string
  gym_name: string
  timezone: string
  member_id: string
  first_name: string
  last_name: string
  status: string
}

export interface MembershipPlan {
  id: string
  name: string
  duration_days: number
  price_minor: number
  currency: string
  is_active: boolean
}

export interface ReminderRule {
  id?: string
  days_before_expiry: number
  channel: 'email'
  is_enabled: boolean
}

export interface Reminder {
  id: string
  member_id: string
  member_name?: string
  channel: 'email' | 'sms'
  scheduled_for: string
  status: 'pending' | 'sending' | 'sent' | 'failed' | 'cancelled'
  last_error?: string | null
}

export interface AtRiskMember {
  member_id: string
  first_name: string
  last_name: string
  email?: string | null
  reason_code: string
  explanation?: string
  last_check_in_at?: string | null
  days_since_check_in?: number | null
  membership_ends_on?: string | null
}

export interface DashboardData {
  active_members: number
  check_ins_today: number
  check_ins_this_week: number
  renewals_due: number
  at_risk_members: number
  attendance_series: { date: string; check_ins: number }[]
  recent_check_ins: {
    id: string
    member_id: string
    member_name: string
    checked_in_at: string
    source: string
  }[]
}

export interface DashboardResponse {
  active_members: number
  at_risk_members: number
  check_ins: { total: number; series: { date: string; count: number }[] }
  upcoming_renewals: { member_id: string; first_name: string; last_name: string; ends_on: string }[]
  risk_counts: { inactive: number; renewal_due: number }
  recent_check_ins?: {
    id: string
    member_id: string
    member_name: string
    checked_in_at: string
    source: string
  }[]
}

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}
