import { useCallback, useEffect, useState } from 'react'
import { Activity, CalendarDays, Check, CreditCard, Dumbbell, LogOut, QrCode, UserRound } from 'lucide-react'
import { api, type Page } from './api'

type MemberAccount = {
  gym_id: string
  gym_name: string
  timezone: string
  member_id: string
  first_name: string
  last_name: string
  member_status: string
  current_membership: {
    id: string
    starts_on: string
    ends_on: string
    status: string
    price_minor: number
    currency: string
  } | null
  fees_due: { currency: string; amount_minor: number }[]
  last_check_in_at: string | null
}

type Attendance = { id: string; checked_in_at: string; source: string }
type Membership = { id: string; plan_name: string; starts_on: string; ends_on: string; status: string; price_minor: number; currency: string }
type Fee = {
  id: string
  amount_minor: number
  currency: string
  due_on: string
  status: string
  payment: { paid_at: string; payment_method: string; reference?: string | null } | null
}
type CheckinPreview = { code: string; gym_name: string; membership_ends_on: string }

function localDate(value: string, timezone: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeZone: timezone }).format(new Date(`${value}T12:00:00Z`))
}

function money(amount: number, currency: string) {
  return new Intl.NumberFormat(undefined, { style: 'currency', currency }).format(amount / 100)
}

function checkinCodeFromHash() {
  const hash = window.location.hash.slice(1)
  const queryAt = hash.indexOf('?')
  const keyValue = queryAt < 0 ? hash : hash.slice(0, queryAt)
  if (keyValue.startsWith('gym-checkin=')) return keyValue.slice('gym-checkin='.length)
  if (keyValue === 'gym-checkin') return new URLSearchParams(hash.slice(queryAt + 1)).get('code')
  return null
}

export function MemberPortal({ onLogout, onBack, initialAccount }: { onLogout: () => void; onBack?: () => void; initialAccount?: string }) {
  const [accounts, setAccounts] = useState<MemberAccount[]>([])
  const [account, setAccount] = useState<MemberAccount | null>(null)
  const [attendance, setAttendance] = useState<Attendance[]>([])
  const [memberships, setMemberships] = useState<Membership[]>([])
  const [fees, setFees] = useState<Fee[]>([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [scanning, setScanning] = useState(false)
  const [manualCode, setManualCode] = useState('')
  const [pendingCheckin, setPendingCheckin] = useState<CheckinPreview | null>(null)

  const load = useCallback(async (gymId?: string) => {
    const result = await api<{ accounts: MemberAccount[] }>('/member/me')
    setAccounts(result.accounts)
    const selected = result.accounts.find((item) => item.gym_id === gymId)
      ?? result.accounts.find((item) => item.gym_id === initialAccount)
      ?? result.accounts[0]
      ?? null
    setAccount(selected)
    if (selected) {
      const [visits, ledger, membershipHistory] = await Promise.all([
        api<Page<Attendance>>(`/member/me/attendance?gym_id=${selected.gym_id}&limit=50&offset=0`),
        api<Page<Fee>>(`/member/me/fees?gym_id=${selected.gym_id}&limit=50&offset=0`),
        api<{ items: Membership[] }>(`/member/me/memberships?gym_id=${selected.gym_id}`),
      ])
      setAttendance(visits.items)
      setFees(ledger.items)
      setMemberships(membershipHistory.items)
    }
  }, [initialAccount])

  useEffect(() => {
    void Promise.resolve().then(() => load()).catch((cause: unknown) => setError(cause instanceof Error ? cause.message : 'Could not load member details.'))
  }, [load])

  const previewCheckin = useCallback(async (code: string) => {
    setError('')
    setNotice('')
    try {
      const preview = await api<{ gym_name: string; membership_ends_on: string }>(`/member/check-in-codes/${code}`)
      setPendingCheckin({ code, ...preview })
      setScanning(false)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not verify this gym check-in code.')
    }
  }, [])

  const checkIn = useCallback(async () => {
    if (!pendingCheckin) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await api<{ outcome: string }>('/member/check-ins/qr', {
        method: 'POST',
        body: JSON.stringify({ checkin_code_id: pendingCheckin.code, request_id: crypto.randomUUID() }),
      })
      setNotice(result.outcome === 'duplicate' ? 'Your recent check-in is already recorded.' : 'Check-in recorded. Have a great workout!')
      setPendingCheckin(null)
      await load(account?.gym_id)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not record your check-in.')
    } finally {
      setBusy(false)
      setScanning(false)
    }
  }, [account, load, pendingCheckin])

  useEffect(() => {
    const code = checkinCodeFromHash()
    if (code && account) {
      window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`)
      const frame = window.requestAnimationFrame(() => void previewCheckin(code))
      return () => window.cancelAnimationFrame(frame)
    }
  }, [account, previewCheckin])

  useEffect(() => {
    if (!scanning) return
    let stopped = false
    let scanner: import('html5-qrcode').Html5Qrcode | null = null
    void import('html5-qrcode').then(({ Html5Qrcode }) => {
      if (stopped) return
      scanner = new Html5Qrcode('member-qr-reader')
      return scanner.start({ facingMode: 'environment' }, { fps: 10, qrbox: { width: 220, height: 220 } }, (value) => {
        if (stopped) return
        stopped = true
        const code = checkinCodeFromValue(value)
        if (code) void previewCheckin(code)
        else {
          setError('This is not a gym check-in QR code.')
        }
      }, () => undefined)
    }).catch((cause: unknown) => {
      setError(cause instanceof Error ? cause.message : 'Could not open the camera.')
    })
    return () => { stopped = true; if (scanner) void scanner.stop().catch(() => undefined) }
  }, [scanning, previewCheckin])

  if (!account) return <main className="member-portal"><div className="member-card"><p>{error || 'Loading your member account…'}</p></div></main>
  return <main className="member-portal">
    <header className="member-portal-header">
      <div className="member-brand"><span className="brand-mark"><Dumbbell size={19} /></span><strong>formwell</strong></div>
      <div className="member-header-actions">{onBack && <button className="button button-secondary button-small" onClick={onBack}>Back to workspace</button>}<button className="button button-secondary button-small" onClick={onLogout}><LogOut size={15} /> Sign out</button></div>
    </header>
    {accounts.length > 1 && <label className="member-gym-select">Gym<select value={account.gym_id} onChange={(event) => void load(event.target.value)}>{accounts.map((item) => <option value={item.gym_id} key={item.gym_id}>{item.gym_name}</option>)}</select></label>}
    <section className="member-welcome">
      <div><span className="member-eyebrow">{account.gym_name}</span><h1>Welcome, {account.first_name}</h1><p>Your membership, visits, and fee details in one place.</p></div>
      <UserRound size={30} />
    </section>
    {error && <div className="notice member-message" role="alert">{error}</div>}
    {notice && <div className="notice member-message" role="status">{notice}</div>}
    <section className="member-summary-grid">
      <article className="member-card"><div className="member-card-title"><CreditCard size={17} /> Current membership</div>
        {account.current_membership ? <><strong>{account.current_membership.status}</strong><p>Valid through {localDate(account.current_membership.ends_on, account.timezone)}</p><span>{money(account.current_membership.price_minor, account.current_membership.currency)}</span></> : <p>No active membership. Please contact your gym.</p>}
      </article>
      <article className="member-card"><div className="member-card-title"><Activity size={17} /> Fee balance</div>
        {account.fees_due.length ? account.fees_due.map((item) => <strong key={item.currency}>{money(item.amount_minor, item.currency)} due</strong>) : <strong>No outstanding fees</strong>}
        <p>Payment history is listed below.</p>
      </article>
      <article className="member-card member-checkin-card"><div className="member-card-title"><QrCode size={17} /> At the gym?</div>
        <p>Scan the QR code displayed at your gym to record your visit.</p>
        {!scanning ? <button className="button button-primary" disabled={busy} onClick={() => setScanning(true)}><QrCode size={16} /> Scan gym QR</button> : <><div id="member-qr-reader" className="member-qr-reader" /><button className="button button-secondary button-small" onClick={() => setScanning(false)}>Cancel scan</button></>}
        {!scanning && <form className="member-code-entry" onSubmit={(event) => {
          event.preventDefault()
          const code = checkinCodeFromValue(manualCode.trim())
          if (code) void previewCheckin(code)
          else setError('Enter a valid gym check-in URL or code.')
        }}><input aria-label="Gym check-in URL or code" value={manualCode} onChange={(event) => setManualCode(event.target.value)} placeholder="Or paste gym QR link/code" /><button className="button button-secondary button-small">Continue</button></form>}
        {pendingCheckin && <div className="member-checkin-confirm"><strong>{pendingCheckin.gym_name}</strong><span>Membership active through {localDate(pendingCheckin.membership_ends_on, account.timezone)}.</span><button className="button button-primary button-small" disabled={busy} onClick={() => void checkIn()}>{busy ? 'Recording…' : 'Confirm check-in'}</button><button className="text-button" onClick={() => setPendingCheckin(null)}>Cancel</button></div>}
      </article>
    </section>
    <div className="member-history-grid">
      <section className="member-card"><div className="member-card-title"><CreditCard size={17} /> Membership history</div>
        {memberships.length ? <ul className="member-list">{memberships.map((item) => <li key={item.id}><span>{item.plan_name}<small> · {localDate(item.starts_on, account.timezone)} – {localDate(item.ends_on, account.timezone)}</small></span><strong className={`fee-${item.status}`}>{item.status}</strong></li>)}</ul> : <p>No membership periods recorded yet.</p>}
      </section>
      <section className="member-card"><div className="member-card-title"><CalendarDays size={17} /> Attendance history</div>
        {attendance.length ? <ul className="member-list">{attendance.map((item) => <li key={item.id}><span>{new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short', timeZone: account.timezone }).format(new Date(item.checked_in_at))}</span><small>{item.source === 'qr' ? 'QR check-in' : 'Staff check-in'}</small></li>)}</ul> : <p>No visits recorded yet.</p>}
      </section>
      <section className="member-card"><div className="member-card-title"><CreditCard size={17} /> Fee history</div>
        {fees.length ? <ul className="member-list">{fees.map((fee) => <li key={fee.id}><span>{money(fee.amount_minor, fee.currency)} <small>· due {localDate(fee.due_on, account.timezone)}</small></span><strong className={`fee-${fee.status}`}>{fee.status}</strong></li>)}</ul> : <p>No fees recorded yet.</p>}
      </section>
    </div>
    <footer className="member-portal-footer"><Check size={14} /> Your account can only view your own member records.</footer>
  </main>
}

function checkinCodeFromValue(value: string) {
  try {
    const parsed = new URL(value)
    const hash = parsed.hash.slice(1)
    if (hash.startsWith('gym-checkin=')) return hash.slice('gym-checkin='.length)
    if (hash.startsWith('gym-checkin?')) return new URLSearchParams(hash.slice('gym-checkin?'.length)).get('code')
    return null
  } catch {
    return /^[0-9a-f-]{36}$/i.test(value) ? value : null
  }
}
