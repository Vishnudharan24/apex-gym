import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react'
import {
  Activity,
  ArrowUpRight,
  Bell,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  CreditCard,
  Dumbbell,
  LayoutDashboard,
  LogOut,
  Menu,
  Plus,
  QrCode,
  Copy,
  Search,
  Settings,
  ShieldAlert,
  Sparkles,
  UserRound,
  UsersRound,
  X,
  Mail,
} from 'lucide-react'
import { ApiError, api, login, register, restoreSession, setAccessToken } from './api'
import type { AtRiskMember, DashboardData, DashboardResponse, Gym, Member, MemberPortalAccount, MembershipPlan, Page, Reminder, ReminderRule } from './api'
import { QRCodeSVG } from 'qrcode.react'
import { MemberPortal } from './MemberPortal'
import { MemberInvitation } from './MemberInvitation'
import { readMemberInvitation } from './memberInvitationLink'
import { GymCheckInCodes } from './GymCheckInCodes'
import { MemberFeesAdmin } from './MemberFeesAdmin'
import './App.css'

const AttendanceChart = lazy(() => import('./AttendanceChart').then((module) => ({ default: module.AttendanceChart })))

type View = 'overview' | 'members' | 'plans' | 'attendance' | 'retention' | 'reminders' | 'gym-qr'
type UserInfo = { id: string; email: string; name?: string; display_name?: string }
type ApiCollection<T> = Page<T> | T[] | { rules: T[] }
type MeResponse = {
  user: UserInfo
  gyms?: Gym[]
  member_accounts?: MemberPortalAccount[]
  memberships?: { gym_id: string; gym_name: string; role: 'owner' | 'staff'; timezone?: string }[]
}

const emptyDashboard: DashboardData = {
  active_members: 0,
  check_ins_today: 0,
  check_ins_this_week: 0,
  renewals_due: 0,
  at_risk_members: 0,
  attendance_series: [],
  recent_check_ins: [],
}

const navItems: { id: View; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'members', label: 'Members', icon: UsersRound },
  { id: 'plans', label: 'Memberships', icon: CreditCard },
  { id: 'attendance', label: 'Attendance', icon: CalendarDays },
  { id: 'retention', label: 'Retention', icon: Sparkles },
  { id: 'reminders', label: 'Renewal reminders', icon: Mail },
  { id: 'gym-qr', label: 'Gym check-in QR', icon: QrCode },
]

function displayDate(value?: string | null, timezone?: string) {
  if (!value) return 'No visits yet'
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value)
  const date = new Date(dateOnly ? `${value}T12:00:00Z` : value)
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    timeZone: dateOnly ? 'UTC' : timezone,
  }).format(date)
}

function displayTime(value?: string | null, timezone?: string) {
  if (!value) return '—'
  return new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit', timeZone: timezone }).format(new Date(value))
}

function dateInTimezone(timezone: string) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date())
  const part = (type: string) => parts.find((item) => item.type === type)?.value
  return `${part('year')}-${part('month')}-${part('day')}`
}

function shiftDate(value: string, days: number) {
  const date = new Date(`${value}T12:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

function collectionItems<T>(collection: ApiCollection<T>) {
  if (Array.isArray(collection)) return collection
  if ('items' in collection) return collection.items
  return collection.rules
}

function initials(first?: string, last?: string) {
  return `${first?.[0] ?? ''}${last?.[0] ?? ''}`.toUpperCase() || 'M'
}

function friendlyReason(reason: string) {
  if (reason === 'renewal_due') return 'Membership ending soon'
  if (reason === 'attendance_declining') return 'Attendance is declining'
  if (reason === 'inactive') return 'Has not visited recently'
  return 'Needs a check-in'
}

function App() {
  const [user, setUser] = useState<UserInfo | null>(null)
  const [gym, setGym] = useState<Gym | null>(null)
  const [memberAccounts, setMemberAccounts] = useState<MemberPortalAccount[]>([])
  const [memberPortalVisible, setMemberPortalVisible] = useState(false)
  const [view, setView] = useState<View>('overview')
  const [dashboard, setDashboard] = useState<DashboardData>(emptyDashboard)
  const [members, setMembers] = useState<Member[]>([])
  const [plans, setPlans] = useState<MembershipPlan[]>([])
  const [reminders, setReminders] = useState<Reminder[]>([])
  const [reminderRules, setReminderRules] = useState<ReminderRule[]>([])
  const [atRisk, setAtRisk] = useState<AtRiskMember[]>([])
  const [loading, setLoading] = useState(true)
  const [startupError, setStartupError] = useState('')
  const [refreshing, setRefreshing] = useState(false)
  const [notice, setNotice] = useState('')
  const [search, setSearch] = useState('')
  const [mobileNav, setMobileNav] = useState(false)
  const [modal, setModal] = useState<'member' | 'checkin' | null>(null)
  const [qrCredential, setQrCredential] = useState<{ memberName: string; value: string } | null>(null)
  const [membershipTarget, setMembershipTarget] = useState<Member | null>(null)
  const [feesTarget, setFeesTarget] = useState<Member | null>(null)
  const [memberInviteUrl, setMemberInviteUrl] = useState('')

  const gymId = gym?.id

  useEffect(() => {
    if (view !== 'reminders' || !gymId) return
    void Promise.all([
      api<ApiCollection<Reminder>>(`/gyms/${gymId}/reminders?limit=100&offset=0`),
      gym?.role === 'owner'
        ? api<ApiCollection<ReminderRule>>(`/gyms/${gymId}/reminder-rules`)
        : Promise.resolve([] as ReminderRule[]),
    ]).then(([reminderPage, rulePage]) => {
      setReminders(collectionItems(reminderPage))
      setReminderRules(collectionItems(rulePage))
    }).catch((error: unknown) => {
      setNotice(error instanceof Error ? error.message : 'Could not load renewal reminders.')
    })
  }, [view, gymId, gym?.role])

  const loadWorkspace = useCallback(async (selectedGym?: Gym) => {
    const me = await api<MeResponse>('/auth/me')
    const memberships = me.gyms ?? me.memberships?.map((item) => ({
      id: item.gym_id,
      name: item.gym_name,
      timezone: item.timezone ?? 'UTC',
      role: item.role,
    }))
    setUser(me.user)
    setMemberAccounts(me.member_accounts ?? [])
    if (window.location.hash.startsWith('#gym-checkin=') && me.member_accounts?.length) setMemberPortalVisible(true)
    if (!memberships?.length && me.member_accounts?.length) {
      setGym(null)
      return
    }
    const activeGym = (selectedGym && memberships?.find((item) => item.id === selectedGym.id))
      ?? selectedGym
      ?? memberships?.[0]
      ?? null
    if (!activeGym?.id) throw new Error('Your account is not associated with a gym workspace.')
    const today = dateInTimezone(activeGym.timezone)
    const [summary, risk, planPage, memberPage] = await Promise.all([
      api<DashboardResponse>(`/gyms/${activeGym.id}/dashboard?from=${shiftDate(today, -6)}&to=${today}`),
      api<Page<AtRiskMember> | AtRiskMember[]>(
        `/gyms/${activeGym.id}/retention/at-risk?inactive_days=14&renewal_days=30&limit=8`,
      ),
      api<Page<MembershipPlan> | MembershipPlan[]>(`/gyms/${activeGym.id}/plans?limit=100&offset=0`),
      api<Page<Member>>(`/gyms/${activeGym.id}/members?limit=100&offset=0`),
    ])
    const riskItems = collectionItems(risk)
    const memberById = new Map(memberPage.items.map((member) => [member.id, member]))
    setGym(activeGym)
    setDashboard({
      ...emptyDashboard,
      active_members: summary.active_members,
      check_ins_today: summary.check_ins.series.find((item) => item.date === today)?.count ?? 0,
      check_ins_this_week: summary.check_ins.total,
      renewals_due: summary.risk_counts.renewal_due,
      at_risk_members: summary.at_risk_members,
      attendance_series: summary.check_ins.series.map((item) => ({ date: item.date, check_ins: item.count })),
      recent_check_ins: summary.recent_check_ins ?? [],
    })
    setAtRisk(riskItems.map((item) => {
      const member = memberById.get(item.member_id)
      return {
        ...item,
        first_name: item.first_name || member?.first_name || 'Gym',
        last_name: item.last_name || member?.last_name || 'member',
        email: item.email ?? member?.email,
      }
    }))
    setPlans(Array.isArray(planPage) ? planPage : planPage.items)
    setMembers(memberPage.items)
  }, [])

  useEffect(() => {
    let active = true
    const bootstrap = async () => {
      try {
        const token = await restoreSession()
        if (!active) return
        if (!token) return
        await loadWorkspace()
      } catch (error) {
        setAccessToken(null)
        if (active) {
          setUser(null)
          setStartupError(error instanceof ApiError && error.status === 401
            ? ''
            : error instanceof ApiError
              ? error.message
              : 'Could not connect to the gym service. Check that the API is running, then try again.')
        }
      } finally {
        if (active) setLoading(false)
      }
    }
    void bootstrap()
    const onUnauthorized = () => {
      setUser(null)
      setGym(null)
      setMemberAccounts([])
      setMemberPortalVisible(false)
    }
    window.addEventListener('gym:unauthorized', onUnauthorized)
    return () => {
      active = false
      window.removeEventListener('gym:unauthorized', onUnauthorized)
    }
  }, [loadWorkspace])

  const refresh = async () => {
    if (!gymId) return
    setRefreshing(true)
    try {
      await loadWorkspace(gym ?? undefined)
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not refresh the dashboard.')
    } finally {
      setRefreshing(false)
    }
  }

  const handleLogin = async (email: string, password: string) => {
    const session = await login(email, password)
    setAccessToken(session.access_token)
    await loadWorkspace()
  }

  const handleRegister = async (input: {
    gym_name: string
    timezone: string
    owner_name: string
    email: string
    password: string
  }) => {
    const result = await register(input)
    setAccessToken(result.access_token)
    await loadWorkspace(result.gym)
  }

  const handleMemberInvite = async (input: { email: string; token: string; password: string; display_name: string }) => {
    const result = await api<{ access_token: string }>('/auth/member-invitations/accept', {
      method: 'POST',
      body: JSON.stringify(input),
    })
    setAccessToken(result.access_token)
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`)
    await loadWorkspace()
  }

  const handleLogout = async () => {
    try {
      await api('/auth/logout', { method: 'POST' }, false)
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Session ended; sign in again to continue.')
    } finally {
      setAccessToken(null)
      setUser(null)
      setGym(null)
      setMemberAccounts([])
      setMemberPortalVisible(false)
      setDashboard(emptyDashboard)
    }
  }

  const createMember = async (form: HTMLFormElement) => {
    if (!gymId) return
    const data = new FormData(form)
    try {
      await api<Member>(`/gyms/${gymId}/members`, {
        method: 'POST',
        body: JSON.stringify({
          first_name: data.get('first_name'),
          last_name: data.get('last_name'),
          email: data.get('email') || null,
          phone: data.get('phone') || null,
          email_opted_in: data.get('email_opted_in') === 'on',
          sms_opted_in: false,
          initial_membership: data.get('plan_id')
            ? { plan_id: data.get('plan_id'), starts_on: data.get('starts_on') }
            : undefined,
        }),
      })
      setModal(null)
      setNotice('Member added successfully.')
      await refresh()
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not add member.')
    }
  }

  const createPlan = async (form: HTMLFormElement) => {
    if (!gymId) return
    const data = new FormData(form)
    try {
      await api(`/gyms/${gymId}/plans`, {
        method: 'POST',
        body: JSON.stringify({
          name: data.get('name'),
          duration_days: Number(data.get('duration_days')),
          price_minor: Math.round(Number(data.get('price')) * 100),
          currency: data.get('currency'),
        }),
      })
      setNotice('Membership plan created.')
      await refresh()
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not create the plan.')
    }
  }

  const issueQr = async (member: Member) => {
    if (!gymId) return
    try {
      const result = await api<{ credential: string }>(
        `/gyms/${gymId}/members/${member.id}/credentials`,
        { method: 'POST' },
      )
      setQrCredential({ memberName: `${member.first_name} ${member.last_name}`, value: result.credential })
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not issue a QR code.')
    }
  }

  const renewMembership = async (member: Member, form: HTMLFormElement) => {
    if (!gymId) return
    const data = new FormData(form)
    try {
      await api(`/gyms/${gymId}/members/${member.id}/memberships`, {
        method: 'POST',
        body: JSON.stringify({
          plan_id: data.get('plan_id'),
          starts_on: data.get('starts_on'),
        }),
      })
      setMembershipTarget(null)
      setNotice(`Membership updated for ${member.first_name} ${member.last_name}.`)
      await refresh()
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not create the membership.')
    }
  }

  const saveReminderRules = async (rules: ReminderRule[]) => {
    if (!gymId) return
    try {
      const saved = await api<ApiCollection<ReminderRule>>(`/gyms/${gymId}/reminder-rules`, {
        method: 'PUT',
        body: JSON.stringify({ rules }),
      })
      setReminderRules(collectionItems(saved))
      setNotice('Renewal reminder settings saved.')
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not save reminder settings.')
    }
  }

  const retryReminder = async (reminderId: string) => {
    if (!gymId) return
    try {
      await api(`/gyms/${gymId}/reminders/${reminderId}/retry`, { method: 'POST' })
      const page = await api<Page<Reminder> | Reminder[]>(`/gyms/${gymId}/reminders?limit=100&offset=0`)
      setReminders(Array.isArray(page) ? page : page.items)
      setNotice('Reminder retry queued.')
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not retry this reminder.')
    }
  }

  const recordManualCheckIn = async (memberId: string) => {
    if (!gymId) return
    try {
      const result = await api<{ outcome: string }>('/gyms/' + gymId + '/check-ins/manual', {
        method: 'POST',
        body: JSON.stringify({ member_id: memberId, request_id: crypto.randomUUID() }),
      })
      setModal(null)
      setNotice(result.outcome === 'duplicate' ? 'This member checked in moments ago.' : 'Check-in recorded.')
      await refresh()
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Could not record check-in.')
    }
  }

  const filteredMembers = useMemo(() => {
    const term = search.trim().toLowerCase()
    if (!term) return members
    return members.filter((member) =>
      `${member.first_name} ${member.last_name} ${member.email ?? ''}`.toLowerCase().includes(term),
    )
  }, [members, search])

  if (loading) return <div className="loading-screen"><span className="loader" /> Loading your workspace…</div>
  if (!user) {
    const invitation = readMemberInvitation()
    if (invitation) return <MemberInvitation email={invitation.email} onAccept={handleMemberInvite} />
    return <AuthScreen onLogin={handleLogin} onRegister={handleRegister} serviceError={startupError} onRetry={() => {
      setLoading(true)
      setStartupError('')
      void restoreSession().then(async (token) => {
        if (!token) return
        await loadWorkspace()
      }).catch((error: unknown) => {
        setStartupError(error instanceof Error ? error.message : 'Could not connect to the gym service.')
      }).finally(() => setLoading(false))
    }} />
  }
  if ((!gym || memberPortalVisible) && memberAccounts.length) {
    return <MemberPortal
      onLogout={handleLogout}
      onBack={gym ? () => setMemberPortalVisible(false) : undefined}
      initialAccount={new URLSearchParams(window.location.hash.slice(1).split('?').at(-1) ?? '').get('gym_id') ?? undefined}
    />
  }
  if (!gym) return <AuthScreen onLogin={handleLogin} onRegister={handleRegister} serviceError={startupError} onRetry={() => setLoading(true)} />

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileNav ? 'sidebar-open' : ''}`}>
        <div className="brand">
          <div className="brand-mark"><Dumbbell size={19} strokeWidth={2.5} /></div>
          <span>form<span className="brand-light">well</span></span>
          <button className="icon-button mobile-close" onClick={() => setMobileNav(false)} aria-label="Close navigation"><X size={18} /></button>
        </div>
        <div className="workspace-switch">
          <div className="workspace-logo">{gym.name.slice(0, 1).toUpperCase()}</div>
          <div className="workspace-copy"><strong>{gym.name}</strong><span>Gym workspace</span></div>
          <ChevronDown size={16} className="muted" />
        </div>
        <div className="nav-section-label">WORKSPACE</div>
        <nav className="primary-nav" aria-label="Main navigation">
          {navItems.filter((item) => item.id !== 'gym-qr' || gym.role === 'owner').map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              className={`nav-item ${view === id ? 'nav-item-active' : ''}`}
              onClick={() => { setView(id); setMobileNav(false) }}
            >
              <Icon size={18} strokeWidth={1.8} />
              <span>{label}</span>
              {id === 'retention' && dashboard.at_risk_members > 0 && <span className="nav-count">{dashboard.at_risk_members}</span>}
            </button>
          ))}
          {memberAccounts.length > 0 && <button className="nav-item" onClick={() => { setMemberPortalVisible(true); setMobileNav(false) }}><UserRound size={18} strokeWidth={1.8} /><span>My member portal</span></button>}
        </nav>
        <div className="sidebar-bottom">
          <button className="nav-item"><Settings size={18} strokeWidth={1.8} /><span>Settings</span></button>
          <div className="sidebar-help"><div className="help-icon"><CircleHelp size={17} /></div><div><strong>Need a hand?</strong><span>Visit our help center</span></div><ChevronRight size={16} /></div>
          <div className="profile-row">
            <div className="profile-avatar">{initials(user.name ?? user.display_name ?? user.email.split('@')[0], '')}</div>
            <div className="profile-copy"><strong>{user.name || user.display_name || user.email.split('@')[0]}</strong><span>{user.email}</span></div>
            <button className="icon-button" onClick={handleLogout} aria-label="Sign out" title="Sign out"><LogOut size={17} /></button>
          </div>
        </div>
      </aside>

      {mobileNav && <button className="nav-scrim" onClick={() => setMobileNav(false)} aria-label="Close navigation" />}

      <main className="main-content">
        <header className="topbar">
          <button className="icon-button menu-button" onClick={() => setMobileNav(true)} aria-label="Open navigation"><Menu size={20} /></button>
          <div className="breadcrumb"><span>Workspace</span><ChevronRight size={14} /><strong>{navItems.find((item) => item.id === view)?.label}</strong></div>
          <div className="topbar-actions">
            <div className="today-label"><span className="online-dot" /> All systems operational</div>
            <button className="icon-button notification-button" aria-label="Notifications"><Bell size={18} /><i /></button>
            <button className="top-avatar" title={user.email}>{initials(user.name ?? user.display_name ?? user.email.split('@')[0], '')}</button>
          </div>
        </header>

        {notice && <div className="notice" role="status">{notice}<button onClick={() => setNotice('')} aria-label="Dismiss"><X size={16} /></button></div>}

        {view === 'overview' && (
          <Overview
            gym={gym}
            dashboard={dashboard}
            atRisk={atRisk}
            refreshing={refreshing}
            onRefresh={refresh}
            onViewRetention={() => setView('retention')}
            onCheckIn={() => setModal('checkin')}
            onAddMember={() => setModal('member')}
            onFollowUp={async (member) => {
              try {
                await api(`/gyms/${gym.id}/follow-ups`, {
                  method: 'POST',
                  body: JSON.stringify({
                    member_id: member.member_id,
                    reason_code: member.reason_code,
                    reason_snapshot: {
                      last_check_in_at: member.last_check_in_at,
                      membership_ends_on: member.membership_ends_on,
                      days_since_check_in: member.days_since_check_in,
                    },
                  }),
                })
                setNotice(`Follow-up created for ${member.first_name} ${member.last_name}.`)
              } catch (error) {
                setNotice(error instanceof Error ? error.message : 'Could not create follow-up.')
              }
            }}
          />
        )}
        {view === 'members' && (
          <MembersView
            members={filteredMembers}
            timezone={gym.timezone}
            search={search}
            onSearch={setSearch}
            onAdd={() => setModal('member')}
            onCheckIn={() => setModal('checkin')}
            onIssueQr={issueQr}
            onRenew={(member) => setMembershipTarget(member)}
            isOwner={gym.role === 'owner'}
            onInvite={async (member) => {
              try {
                const result = await api<{ status: string; invitation_url?: string }>(
                  `/gyms/${gym.id}/members/${member.id}/account-invitations`,
                  { method: 'POST' },
                )
                if (result.invitation_url) setMemberInviteUrl(result.invitation_url)
                else setNotice('Member invitation emailed successfully.')
              } catch (error) {
                setNotice(error instanceof Error ? error.message : 'Could not invite this member.')
              }
            }}
            onFees={(member) => setFeesTarget(member)}
            onRevokeAccount={async (member) => {
              try {
                await api(`/gyms/${gym.id}/members/${member.id}/account`, { method: 'DELETE' })
                setNotice(`Portal access revoked for ${member.first_name} ${member.last_name}.`)
                await refresh()
              } catch (error) {
                setNotice(error instanceof Error ? error.message : 'Could not revoke member access.')
              }
            }}
          />
        )}
        {view === 'plans' && <PlansView plans={plans} onCreate={createPlan} />}
        {view === 'attendance' && (
          <AttendanceView
            dashboard={dashboard}
            members={members}
            onCheckIn={() => setModal('checkin')}
            onManualCheckIn={recordManualCheckIn}
          />
        )}
        {view === 'retention' && (
          <RetentionView
            members={atRisk}
            onFollowUp={async (member) => {
              try {
                await api(`/gyms/${gym.id}/follow-ups`, {
                  method: 'POST',
                  body: JSON.stringify({ member_id: member.member_id, reason_code: member.reason_code }),
                })
                setNotice(`Follow-up created for ${member.first_name} ${member.last_name}.`)
              } catch (error) {
                setNotice(error instanceof Error ? error.message : 'Could not create follow-up.')
              }
            }}
          />
        )}
        {view === 'reminders' && <RemindersView key={reminderRules.map((rule) => `${rule.id ?? rule.days_before_expiry}-${rule.channel}-${rule.is_enabled}`).join('|')} timezone={gym.timezone} rules={reminderRules} reminders={reminders} role={gym.role ?? 'staff'} onSave={saveReminderRules} onRetry={retryReminder} />}
        {view === 'gym-qr' && gym.role === 'owner' && <GymCheckInCodes gymId={gym.id} onNotice={setNotice} />}
      </main>

      {modal === 'member' && <Modal title="Add a member" onClose={() => setModal(null)}><MemberForm plans={plans} timezone={gym.timezone} onSubmit={createMember} onCancel={() => setModal(null)} /></Modal>}
      {modal === 'checkin' && (
        <Modal title="Member check-in" onClose={() => setModal(null)}>
          <CheckInPanel
            members={members}
            onManual={recordManualCheckIn}
            onQr={async (credential) => {
              if (!gymId) return
              const result = await api<{ outcome: string }>('/gyms/' + gymId + '/check-ins/qr', {
                method: 'POST',
                body: JSON.stringify({ credential, request_id: crypto.randomUUID() }),
              })
              setModal(null)
              setNotice(result.outcome === 'duplicate' ? 'This member checked in moments ago.' : 'Check-in recorded successfully.')
              await refresh()
            }}
          />
        </Modal>
      )}
      {qrCredential && <Modal title="Member QR code" onClose={() => setQrCredential(null)}><CredentialCard memberName={qrCredential.memberName} value={qrCredential.value} /></Modal>}
      {membershipTarget && <Modal title="Add or renew membership" onClose={() => setMembershipTarget(null)}><RenewalForm member={membershipTarget} plans={plans} timezone={gym.timezone} onSubmit={(form) => renewMembership(membershipTarget, form)} onCancel={() => setMembershipTarget(null)} /></Modal>}
      {feesTarget && <Modal title="Member fees" onClose={() => setFeesTarget(null)}><MemberFeesAdmin gymId={gym.id} member={feesTarget} onClose={() => setFeesTarget(null)} onNotice={setNotice} /></Modal>}
      {memberInviteUrl && <Modal title="Member portal invitation" onClose={() => setMemberInviteUrl('')}><div className="invite-link-card"><p>Share this one-time invitation link with the member. It expires in 24 hours.</p><input value={memberInviteUrl} readOnly onFocus={(event) => event.currentTarget.select()} /><button className="button button-primary" onClick={() => void navigator.clipboard.writeText(memberInviteUrl).then(() => setNotice('Invitation link copied.')).catch(() => setNotice('Select and copy the invitation link.'))}><Copy size={15} /> Copy invitation link</button></div></Modal>}
    </div>
  )
}

function AuthScreen({ onLogin, onRegister, serviceError, onRetry }: {
  onLogin: (email: string, password: string) => Promise<void>
  onRegister: (input: { gym_name: string; timezone: string; owner_name: string; email: string; password: string }) => Promise<void>
  serviceError: string
  onRetry: () => void
}) {
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [gymName, setGymName] = useState('')
  const [ownerName, setOwnerName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      if (mode === 'login') await onLogin(email, password)
      else await onRegister({
        gym_name: gymName,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
        owner_name: ownerName,
        email,
        password,
      })
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to continue. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-aside">
        <div className="brand auth-brand"><div className="brand-mark"><Dumbbell size={19} strokeWidth={2.5} /></div><span>Apex <span className="brand-light">Gym</span></span></div>
        <div className="auth-pitch">
          <span className="eyebrow"><Sparkles size={14} /> YOUR GYM, IN GOOD SHAPE</span>
          <h1>Better habits.<br /><span>Stronger community.</span></h1>
          <p>One calm place to understand attendance, support your members, and keep your gym moving forward.</p>
          <div className="pitch-stat"><div className="pitch-avatars"><i>J</i><i>A</i><i>M</i><b>+</b></div><span>Built for the people who make<br />your community stronger.</span></div>
        </div>
        <div className="auth-aside-foot">Simple tools for a stronger community <span>© 2026 Apex Gym</span></div>
      </div>
      <div className="auth-main">
        <div className="auth-mobile-brand"><div className="brand-mark"><Dumbbell size={19} /></div><b>Apex Gym</b></div>
        <div className="auth-form-wrap">
          <span className="auth-kicker">{mode === 'login' ? 'WELCOME BACK' : 'GET STARTED'}</span>
          <h2>{mode === 'login' ? 'Sign in to your gym' : 'Create your workspace'}</h2>
          <p className="auth-subtitle">{mode === 'login' ? 'Enter your details to pick up where you left off.' : 'Set up your gym workspace in just a moment.'}</p>
          {serviceError && <div className="form-error service-error" role="alert">{serviceError}<button onClick={onRetry}>Retry</button></div>}
          {error && <div className="form-error" role="alert">{error}</div>}
          <form onSubmit={submit} className="auth-form">
            {mode === 'register' && <>
              <label>Gym name<input required value={gymName} onChange={(event) => setGymName(event.target.value)} placeholder="e.g. Northside Fitness" autoComplete="organization" /></label>
              <label>Your name<input required value={ownerName} onChange={(event) => setOwnerName(event.target.value)} placeholder="e.g. Alex Morgan" autoComplete="name" /></label>
            </>}
            <label>Email address<input required type="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" autoComplete="email" /></label>
            <label>Password<input required type="password" minLength={mode === 'register' ? 12 : 1} value={password} onChange={(event) => setPassword(event.target.value)} placeholder={mode === 'register' ? 'At least 12 characters' : 'Enter your password'} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} /></label>
            {mode === 'login' && <div className="forgot-row"><span>Secure sign-in</span><ShieldAlert size={14} /> Protected with JWT authentication</div>}
            <button className="button button-primary auth-submit" disabled={busy}>{busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create workspace'}<ChevronRight size={17} /></button>
          </form>
          <div className="auth-switch">
            {mode === 'login' ? 'New to Apex Gym?' : 'Already have a workspace?'}
            <button onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError('') }}>
              {mode === 'login' ? 'Create an account' : 'Sign in'}
            </button>
          </div>
          <p className="auth-terms">By continuing, you confirm you're authorized to manage this gym workspace.</p>
        </div>
        <div className="auth-main-foot"><span>Need help? Contact your gym administrator.</span><span>Made for everyday progress <span className="sun-icon">✳</span></span></div>
      </div>
    </div>
  )
}

function PageHeader({ eyebrow, title, description, children }: {
  eyebrow: string; title: string; description: string; children?: React.ReactNode
}) {
  return <div className="page-heading"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></div><div className="heading-actions">{children}</div></div>
}

function Overview({ gym, dashboard, atRisk, refreshing, onRefresh, onViewRetention, onCheckIn, onAddMember, onFollowUp }: {
  gym: Gym
  dashboard: DashboardData
  atRisk: AtRiskMember[]
  refreshing: boolean
  onRefresh: () => void
  onViewRetention: () => void
  onCheckIn: () => void
  onAddMember: () => void
  onFollowUp: (member: AtRiskMember) => void
}) {
  const [todayLabel] = useState(() => new Intl.DateTimeFormat(undefined, { weekday: 'long', month: 'long', day: 'numeric' }).format(new Date()))
  const chartData = dashboard.attendance_series ?? []
  return (
    <div className="page-wrap">
      <PageHeader eyebrow={`${todayLabel} · ${gym.name}`} title="Good to see you." description="Here's how your community is showing up this week.">
        <button className="button button-secondary" onClick={onRefresh} disabled={refreshing}><Activity size={16} className={refreshing ? 'spin' : ''} /> Refresh</button>
        <button className="button button-primary" onClick={onCheckIn}><QrCode size={17} /> Check in</button>
      </PageHeader>

      <div className="welcome-strip">
        <div className="welcome-symbol"><Sparkles size={20} /></div>
        <div><strong>A little progress, every day.</strong><span>Your members have checked in {dashboard.check_ins_this_week} times this week. Keep the momentum going.</span></div>
        <button className="welcome-link" onClick={onViewRetention}>View retention insights <ArrowUpRight size={15} /></button>
      </div>

      <section className="metric-grid" aria-label="Gym metrics">
        <MetricCard label="Active members" value={dashboard.active_members} hint="Across all memberships" icon={UsersRound} tone="green" />
        <MetricCard label="Visits today" value={dashboard.check_ins_today} hint={`${dashboard.check_ins_this_week} this week`} icon={Activity} tone="blue" trend="up" />
        <MetricCard label="Renewals coming up" value={dashboard.renewals_due} hint="Next 30 days" icon={CalendarDays} tone="amber" />
        <MetricCard label="Need a little love" value={dashboard.at_risk_members} hint="Members to check in with" icon={Sparkles} tone="rose" alert={dashboard.at_risk_members > 0} />
      </section>

      <div className="dashboard-grid">
        <section className="panel attendance-panel">
          <div className="panel-header">
            <div><div className="panel-title">Attendance pulse</div><div className="panel-subtitle">A look at visits over the last 7 days</div></div>
            <button className="select-button">This week <ChevronDown size={15} /></button>
          </div>
          <div className="chart-summary"><strong>{dashboard.check_ins_this_week}</strong><span>total visits this week</span><span className="chart-change"><ArrowUpRight size={14} /> Building consistency</span></div>
          <div className="chart-wrap">
            {chartData.length ? (
              <Suspense fallback={<div className="chart-empty">Loading attendance…</div>}><AttendanceChart data={chartData} /></Suspense>
            ) : <div className="chart-empty"><Activity size={22} /><span>Attendance will appear as members check in.</span></div>}
          </div>
        </section>

        <section className="panel retention-panel">
          <div className="panel-header"><div><div className="panel-title">A little follow-up goes a long way</div><div className="panel-subtitle">Members who may appreciate a check-in</div></div><span className="soft-count">{dashboard.at_risk_members}</span></div>
          {atRisk.length === 0 ? (
            <div className="empty-state"><div className="empty-icon"><Check size={19} /></div><strong>All caught up</strong><span>No members need a follow-up right now.</span></div>
          ) : <div className="risk-list">
            {atRisk.slice(0, 4).map((member) => (
              <div className="risk-row" key={member.member_id}>
                <Avatar first={member.first_name} last={member.last_name} />
                <div className="risk-person"><strong>{member.first_name} {member.last_name}</strong><span>{member.explanation || friendlyReason(member.reason_code)}</span></div>
                <button className="text-button" onClick={() => onFollowUp(member)}>Follow up</button>
              </div>
            ))}
          </div>}
          {atRisk.length > 0 && <button className="panel-footer-link" onClick={onViewRetention}>See all retention insights <ChevronRight size={15} /></button>}
        </section>

        <section className="panel recent-panel">
          <div className="panel-header"><div><div className="panel-title">Recent check-ins</div><div className="panel-subtitle">The latest hellos from your community</div></div><span className="live-label"><i /> LIVE</span></div>
          {dashboard.recent_check_ins?.length ? <div className="recent-list">
            {dashboard.recent_check_ins.slice(0, 5).map((checkin) => (
              <div className="recent-row" key={checkin.id}><Avatar first={checkin.member_name?.split(' ')[0]} last={checkin.member_name?.split(' ')[1]} /><div className="recent-name"><strong>{checkin.member_name}</strong><span>{displayTime(checkin.checked_in_at, gym.timezone)}</span></div><span className="checkin-source">{checkin.source === 'qr' ? 'QR check-in' : 'Staff check-in'}</span></div>
            ))}
          </div> : <div className="mini-empty">No check-ins recorded yet today.</div>}
        </section>

        <section className="panel quick-panel">
          <div className="panel-header"><div><div className="panel-title">Quick actions</div><div className="panel-subtitle">A few shortcuts for your day</div></div></div>
          <button className="quick-action" onClick={onCheckIn}><span className="quick-icon quick-green"><QrCode size={17} /></span><span><strong>Check in a member</strong><small>Scan a QR code or look them up</small></span><ChevronRight size={16} /></button>
          <button className="quick-action" onClick={onAddMember}><span className="quick-icon quick-blue"><UserRound size={17} /></span><span><strong>Add a new member</strong><small>Grow your community</small></span><ChevronRight size={16} /></button>
          <button className="quick-action" onClick={onViewRetention}><span className="quick-icon quick-amber"><Sparkles size={17} /></span><span><strong>Review member signals</strong><small>See who might need support</small></span><ChevronRight size={16} /></button>
        </section>
      </div>
      <div className="page-footnote"><ShieldAlert size={14} /> Member signals are helpful prompts—not predictions. Your team knows your community best.</div>
    </div>
  )
}

function MetricCard({ label, value, hint, icon: Icon, tone, trend, alert }: {
  label: string; value: number; hint: string; icon: typeof UsersRound; tone: string; trend?: 'up'; alert?: boolean
}) {
  return <div className="metric-card"><div className="metric-top"><span>{label}</span><span className={`metric-icon ${tone}`}><Icon size={17} /></span></div><div className="metric-value">{value.toLocaleString()}</div><div className={`metric-hint ${alert ? 'metric-alert' : ''}`}>{trend && <ArrowUpRight size={13} />}{hint}</div></div>
}

function MembersView({ members, timezone, search, onSearch, onAdd, onCheckIn, onIssueQr, onRenew, isOwner, onInvite, onFees, onRevokeAccount }: {
  members: Member[]; timezone: string; search: string; onSearch: (value: string) => void; onAdd: () => void; onCheckIn: () => void; onIssueQr: (member: Member) => void; onRenew: (member: Member) => void; isOwner: boolean; onInvite: (member: Member) => void; onFees: (member: Member) => void; onRevokeAccount: (member: Member) => void
}) {
  return <div className="page-wrap">
    <PageHeader eyebrow="YOUR COMMUNITY" title="Members" description="Keep member details, memberships, and visits in one place.">
      <button className="button button-secondary" onClick={onCheckIn}><QrCode size={16} /> Check in</button>
      <button className="button button-primary" onClick={onAdd}><Plus size={17} /> Add member</button>
    </PageHeader>
    <section className="panel members-panel">
      <div className="table-toolbar"><div><div className="panel-title">All members</div><div className="panel-subtitle">{members.length} members in this view</div></div><label className="search-field"><Search size={16} /><input value={search} onChange={(event) => onSearch(event.target.value)} placeholder="Search members" /></label></div>
      {members.length ? <div className="table-scroll"><table><thead><tr><th>MEMBER</th><th>STATUS</th><th>LAST VISIT</th><th>MEMBERSHIP END</th><th>CONTACT</th><th>ACTIONS</th></tr></thead><tbody>
        {members.map((member) => <tr key={member.id}><td><div className="table-person"><Avatar first={member.first_name} last={member.last_name} /><span><strong>{member.first_name} {member.last_name}</strong><small>Member since {displayDate(member.created_at, timezone)}</small></span></div></td><td><span className={`status-pill status-${member.status}`}>{member.status}</span>{member.portal_account_status && <small className="portal-status">Portal {member.portal_account_status}</small>}</td><td>{displayDate(member.last_check_in_at, timezone)}</td><td>{displayDate(member.membership_ends_on, timezone)}</td><td>{member.email ?? member.phone ?? '—'}</td><td><div className="table-actions"><button className="button button-secondary button-small" onClick={() => onIssueQr(member)}><QrCode size={13} /> QR</button><button className="button button-secondary button-small" onClick={() => onRenew(member)}><CreditCard size={13} /> Plan</button>{isOwner && <><button className="button button-secondary button-small" onClick={() => onFees(member)}>Fees</button>{member.portal_account_status === 'active' ? <button className="button button-secondary button-small" onClick={() => onRevokeAccount(member)}>Revoke portal</button> : member.email && <button className="button button-secondary button-small" onClick={() => onInvite(member)}>Invite</button>}</>}</div></td></tr>)}
      </tbody></table></div> : <div className="empty-table"><div className="empty-icon"><UsersRound size={18} /></div><strong>{search ? 'No members match that search' : 'Your member list starts here'}</strong><span>{search ? 'Try another name or email.' : 'Add your first member to start tracking attendance.'}</span>{!search && <button className="button button-primary" onClick={onAdd}><Plus size={16} /> Add first member</button>}</div>}
    </section>
  </div>
}

function PlansView({ plans, onCreate }: {
  plans: MembershipPlan[]; onCreate: (form: HTMLFormElement) => Promise<void>
}) {
  const [creating, setCreating] = useState(false)
  return <div className="page-wrap">
    <PageHeader eyebrow="MEMBERSHIP OPTIONS" title="Memberships" description="Set up clear, consistent plans for your community.">
      <button className="button button-primary" onClick={() => setCreating(true)}><Plus size={16} /> Create a plan</button>
    </PageHeader>
    {plans.length ? <div className="plan-grid">{plans.map((plan) => (
      <section className="panel plan-card" key={plan.id}>
        <div className="plan-card-top"><span className="plan-symbol"><CreditCard size={17} /></span><span className={`status-pill ${plan.is_active ? 'status-active' : 'status-inactive'}`}>{plan.is_active ? 'Active' : 'Inactive'}</span></div>
        <h2>{plan.name}</h2><p>{plan.duration_days} day{plan.duration_days === 1 ? '' : 's'} of membership</p>
        <div className="plan-price">{new Intl.NumberFormat(undefined, { style: 'currency', currency: plan.currency }).format(plan.price_minor / 100)}<small> / term</small></div>
      </section>
    ))}</div> : <section className="panel empty-table plan-empty"><div className="empty-icon"><CreditCard size={18} /></div><strong>Start with your first membership plan</strong><span>Plans set the duration and price used when members join or renew.</span><button className="button button-primary" onClick={() => setCreating(true)}><Plus size={16} /> Create a plan</button></section>}
    {creating && <Modal title="Create a membership plan" onClose={() => setCreating(false)}><PlanForm onSubmit={async (form) => { await onCreate(form); setCreating(false) }} onCancel={() => setCreating(false)} /></Modal>}
  </div>
}

function AttendanceView({ dashboard, members, onCheckIn, onManualCheckIn }: {
  dashboard: DashboardData; members: Member[]; onCheckIn: () => void; onManualCheckIn: (id: string) => void
}) {
  return <div className="page-wrap">
    <PageHeader eyebrow="SHOWING UP" title="Attendance" description="Every visit is a small win. Here's the latest from your gym."><button className="button button-primary" onClick={onCheckIn}><QrCode size={17} /> Check in a member</button></PageHeader>
    <div className="attendance-summary"><MetricCard label="Visits today" value={dashboard.check_ins_today} hint="Check-ins recorded today" icon={Activity} tone="green" /><MetricCard label="This week" value={dashboard.check_ins_this_week} hint="Visits across the gym" icon={CalendarDays} tone="blue" /><MetricCard label="Active members" value={dashboard.active_members} hint="With a current membership" icon={UsersRound} tone="amber" /></div>
    <section className="panel attendance-detail-panel"><div className="panel-header"><div><div className="panel-title">Attendance this week</div><div className="panel-subtitle">Daily check-ins across your gym</div></div><span className="live-label"><i /> UPDATED LIVE</span></div><div className="large-chart">{dashboard.attendance_series?.length ? <Suspense fallback={<div className="chart-empty">Loading attendance…</div>}><AttendanceChart data={dashboard.attendance_series} /></Suspense> : <div className="chart-empty"><Activity size={24} /><span>Your weekly attendance will show here.</span></div>}</div></section>
    <section className="panel table-panel"><div className="panel-header"><div><div className="panel-title">Quick manual check-in</div><div className="panel-subtitle">Can't scan? Find a member and record their visit.</div></div></div>{members.length ? <div className="manual-list">{members.slice(0, 6).map((member) => <div className="manual-row" key={member.id}><Avatar first={member.first_name} last={member.last_name} /><span><strong>{member.first_name} {member.last_name}</strong><small>{member.email || 'Member'}</small></span><button className="button button-secondary button-small" onClick={() => onManualCheckIn(member.id)}><Check size={14} /> Check in</button></div>)}</div> : <div className="mini-empty">Add a member before recording attendance.</div>}</section>
  </div>
}

function RetentionView({ members, onFollowUp }: {
  members: AtRiskMember[]; onFollowUp: (member: AtRiskMember) => void
}) {
  return <div className="page-wrap">
    <PageHeader eyebrow="PEOPLE FIRST" title="Retention signals" description="A thoughtful nudge can make all the difference. See who's ready for one."><span className="signal-note"><Sparkles size={15} /> Transparent member signals</span></PageHeader>
    <div className="retention-intro"><div className="retention-intro-icon"><Sparkles size={19} /></div><div><strong>These are prompts to connect, not predictions.</strong><span>Signals are based on recent attendance and membership dates. Your team decides what action feels right.</span></div></div>
    <section className="panel retention-table"><div className="table-toolbar"><div><div className="panel-title">Members to check in with</div><div className="panel-subtitle">{members.length} signals · sorted by most recent activity</div></div><span className="soft-count">{members.length}</span></div>
      {members.length ? <div className="table-scroll"><table><thead><tr><th>MEMBER</th><th>WHY WE'RE CHECKING IN</th><th>LAST VISIT</th><th>MEMBERSHIP ENDS</th><th></th></tr></thead><tbody>{members.map((member) => <tr key={`${member.member_id}-${member.reason_code}`}><td><div className="table-person"><Avatar first={member.first_name} last={member.last_name} /><span><strong>{member.first_name} {member.last_name}</strong><small>{member.email || 'No email added'}</small></span></div></td><td><span className="signal-reason"><i />{member.explanation || friendlyReason(member.reason_code)}</span></td><td>{member.last_check_in_at ? `${member.days_since_check_in ?? '—'} days ago` : 'No visits yet'}</td><td>{member.membership_ends_on ? displayDate(member.membership_ends_on) : '—'}</td><td><button className="button button-secondary button-small" onClick={() => onFollowUp(member)}>Create follow-up</button></td></tr>)}</tbody></table></div> : <div className="empty-table"><div className="empty-icon"><Check size={18} /></div><strong>Nothing needs your attention right now</strong><span>We'll surface a helpful prompt when a member could use a check-in.</span></div>}
    </section>
    <div className="page-footnote"><ShieldAlert size={14} /> Signals are deterministic and explainable. They do not predict individual behavior or replace staff judgment.</div>
  </div>
}

function RemindersView({ timezone, rules, reminders, role, onSave, onRetry }: {
  timezone: string
  rules: ReminderRule[]
  reminders: Reminder[]
  role: 'owner' | 'staff'
  onSave: (rules: ReminderRule[]) => Promise<void>
  onRetry: (id: string) => Promise<void>
}) {
  const [draft, setDraft] = useState<ReminderRule[]>(() => rules.map((rule) => ({ ...rule, is_enabled: rule.is_enabled ?? true })))
  const [saving, setSaving] = useState(false)
  const [retrying, setRetrying] = useState<string | null>(null)

  const addRule = () => {
    const usedOffsets = new Set(draft.filter((rule) => rule.channel === 'email').map((rule) => rule.days_before_expiry))
    const nextOffset = [7, 14, 30, 1, 0].find((offset) => !usedOffsets.has(offset)) ?? 7
    setDraft([...draft, { days_before_expiry: nextOffset, channel: 'email', is_enabled: true }])
  }

  const submit = async () => {
    setSaving(true)
    await onSave(draft.map(({ days_before_expiry, channel, is_enabled }) => ({ days_before_expiry, channel, is_enabled })))
    setSaving(false)
  }

  return <div className="page-wrap">
    <PageHeader eyebrow="STAY IN TOUCH" title="Renewal reminders" description="Give members a timely heads-up before their membership ends.">
      {role === 'owner' && <button className="button button-primary" onClick={addRule}><Plus size={16} /> Add reminder rule</button>}
    </PageHeader>
    <div className="reminder-grid">
      <section className="panel reminder-settings">
        <div className="panel-header"><div><div className="panel-title">Reminder schedule</div><div className="panel-subtitle">{role === 'owner' ? 'Choose when members should hear from your gym.' : 'Schedule managed by your gym owner.'}</div></div><Bell size={17} className="reminder-heading-icon" /></div>
        {role !== 'owner' && <div className="mini-empty">Ask your gym owner if you need to change reminder timing.</div>}
        {role === 'owner' && (draft.length ? <div className="rule-list">{draft.map((rule, index) => (
          <div className={`rule-row ${rule.is_enabled ? '' : 'rule-disabled'}`} key={`${rule.days_before_expiry}-${rule.channel}-${index}`}>
            <label className="rule-enabled" aria-label="Enable reminder"><input type="checkbox" checked={rule.is_enabled} disabled={role !== 'owner'} onChange={(event) => setDraft(draft.map((item, itemIndex) => itemIndex === index ? { ...item, is_enabled: event.target.checked } : item))} /></label>
            <span className="rule-before">Send</span>
            <input className="rule-days" type="number" min="0" max="90" value={rule.days_before_expiry} disabled={role !== 'owner'} aria-label="Days before expiry" onChange={(event) => setDraft(draft.map((item, itemIndex) => itemIndex === index ? { ...item, days_before_expiry: Number(event.target.value) } : item))} />
            <span className="rule-before">days before expiry via</span>
            <span className="rule-channel">Email</span>
            {role === 'owner' && <button className="icon-button rule-remove" aria-label="Remove reminder rule" onClick={() => setDraft(draft.filter((_, itemIndex) => itemIndex !== index))}><X size={15} /></button>}
          </div>
        ))}</div> : <div className="mini-empty">No reminder rules yet. Add one to start building your renewal schedule.</div>)}
        <div className="reminder-settings-foot">
          <span><ShieldAlert size={14} /> Messages are sent only when the member has opted in.</span>
          {role === 'owner' && <button className="button button-secondary button-small" disabled={saving} onClick={() => void submit()}>{saving ? 'Saving…' : 'Save schedule'}</button>}
        </div>
      </section>
      <section className="panel reminder-info">
        <div className="reminder-info-icon"><Mail size={18} /></div>
        <strong>Thoughtful timing, no duplicates</strong>
        <p>Each reminder is tied to a member's specific membership period. We track its delivery status so your team can see what was queued, sent, or needs attention.</p>
        <div className="reminder-info-note"><Check size={14} /> A member can opt out at any time.</div>
      </section>
    </div>
    <section className="panel reminders-table">
      <div className="table-toolbar"><div><div className="panel-title">Recent reminder activity</div><div className="panel-subtitle">Scheduled messages and delivery status</div></div><span className="soft-count">{reminders.length}</span></div>
      {reminders.length ? <div className="table-scroll"><table><thead><tr><th>MEMBER</th><th>CHANNEL</th><th>SCHEDULED</th><th>STATUS</th><th>DETAILS</th><th></th></tr></thead><tbody>{reminders.map((reminder) => (
        <tr key={reminder.id}><td><div className="reminder-member"><span className="reminder-person-icon"><UserRound size={14} /></span><span>{reminder.member_name || `Member ${reminder.member_id.slice(0, 8)}`}</span></div></td><td className="reminder-channel">{reminder.channel}</td><td>{displayDate(reminder.scheduled_for, timezone)} · {displayTime(reminder.scheduled_for, timezone)}</td><td><span className={`reminder-status reminder-${reminder.status}`}>{reminder.status}</span></td><td className="reminder-detail">{reminder.last_error || '—'}</td><td>{reminder.status === 'failed' && role === 'owner' && <button className="text-button" disabled={retrying === reminder.id} onClick={async () => { setRetrying(reminder.id); await onRetry(reminder.id); setRetrying(null) }}>{retrying === reminder.id ? 'Retrying…' : 'Retry'}</button>}</td></tr>
      ))}</tbody></table></div> : <div className="empty-table"><div className="empty-icon"><Mail size={17} /></div><strong>No reminders to show</strong><span>Upcoming and sent membership reminders will appear here.</span></div>}
    </section>
  </div>
}

function Avatar({ first, last }: { first?: string; last?: string }) {
  const palette = ['avatar-green', 'avatar-blue', 'avatar-orange', 'avatar-purple', 'avatar-pink']
  const tone = (first?.charCodeAt(0) ?? 0) % palette.length
  return <div className={`member-avatar ${palette[tone]}`}>{initials(first, last)}</div>
}

function Modal({ title, children, onClose }: { title: string; children: React.ReactNode; onClose: () => void }) {
  useEffect(() => {
    const onEscape = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('keydown', onEscape)
    document.body.style.overflow = 'hidden'
    return () => { window.removeEventListener('keydown', onEscape); document.body.style.overflow = '' }
  }, [onClose])
  return <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}><section className="modal-card" role="dialog" aria-modal="true" aria-labelledby="modal-heading"><div className="modal-heading"><div><span className="eyebrow">FORMWELL WORKSPACE</span><h2 id="modal-heading">{title}</h2></div><button className="icon-button" onClick={onClose} aria-label="Close dialog"><X size={18} /></button></div>{children}</section></div>
}

function MemberForm({ plans, timezone, onSubmit, onCancel }: {
  plans: MembershipPlan[]
  timezone: string
  onSubmit: (form: HTMLFormElement) => Promise<void>
  onCancel: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [planId, setPlanId] = useState('')
  const [today] = useState(() => dateInTimezone(timezone))
  return <form className="modal-form" onSubmit={async (event) => { event.preventDefault(); setBusy(true); await onSubmit(event.currentTarget); setBusy(false) }}>
    <div className="form-two-col"><label>First name<input name="first_name" required autoFocus placeholder="First name" /></label><label>Last name<input name="last_name" required placeholder="Last name" /></label></div>
    <label>Email address<input type="email" name="email" placeholder="member@example.com" /></label>
    <label>Phone number<input type="tel" name="phone" placeholder="+1 555 123 4567" /></label>
    <label>Membership plan
      <select name="plan_id" value={planId} onChange={(event) => setPlanId(event.target.value)}>
        <option value="">Add member without a plan</option>
        {plans.filter((plan) => plan.is_active).map((plan) => <option value={plan.id} key={plan.id}>{plan.name} · {plan.duration_days} days</option>)}
      </select>
    </label>
    {planId && <label>Membership starts<input type="date" name="starts_on" defaultValue={today} required /></label>}
    {!plans.length && <div className="inline-hint">Create a membership plan first to assign one here.</div>}
    <label className="checkbox-line"><input type="checkbox" name="email_opted_in" /> Member has opted in to email reminders</label>
    <div className="modal-actions"><button type="button" className="button button-secondary" onClick={onCancel}>Cancel</button><button className="button button-primary" disabled={busy}>{busy ? 'Saving…' : 'Add member'}<Plus size={16} /></button></div>
  </form>
}

function PlanForm({ onSubmit, onCancel }: { onSubmit: (form: HTMLFormElement) => Promise<void>; onCancel: () => void }) {
  const [busy, setBusy] = useState(false)
  return <form className="modal-form" onSubmit={async (event) => { event.preventDefault(); setBusy(true); await onSubmit(event.currentTarget); setBusy(false) }}>
    <label>Plan name<input name="name" required autoFocus placeholder="e.g. Monthly membership" /></label>
    <div className="form-two-col"><label>Duration in days<input name="duration_days" type="number" min="1" max="1095" required defaultValue="30" /></label><label>Price<input name="price" type="number" min="0" step="0.01" required placeholder="0.00" /></label></div>
    <label>Currency<select name="currency" defaultValue="USD"><option value="USD">USD — US Dollar</option><option value="INR">INR — Indian Rupee</option><option value="EUR">EUR — Euro</option><option value="GBP">GBP — Pound Sterling</option><option value="CAD">CAD — Canadian Dollar</option><option value="AUD">AUD — Australian Dollar</option></select></label>
    <div className="modal-actions"><button type="button" className="button button-secondary" onClick={onCancel}>Cancel</button><button className="button button-primary" disabled={busy}>{busy ? 'Saving…' : 'Create plan'}<Plus size={16} /></button></div>
  </form>
}

function RenewalForm({ member, plans, timezone, onSubmit, onCancel }: {
  member: Member
  plans: MembershipPlan[]
  timezone: string
  onSubmit: (form: HTMLFormElement) => Promise<void>
  onCancel: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [today] = useState(() => dateInTimezone(timezone))
  const defaultStart = member.membership_ends_on && member.membership_ends_on > today
    ? member.membership_ends_on
    : today
  return <form className="modal-form" onSubmit={async (event) => { event.preventDefault(); setBusy(true); await onSubmit(event.currentTarget); setBusy(false) }}>
    <div className="member-context"><Avatar first={member.first_name} last={member.last_name} /><span><strong>{member.first_name} {member.last_name}</strong><small>Membership history is preserved.</small></span></div>
    <label>Plan<select name="plan_id" required defaultValue=""><option value="" disabled>Select a membership plan</option>{plans.filter((plan) => plan.is_active).map((plan) => <option value={plan.id} key={plan.id}>{plan.name} · {plan.duration_days} days</option>)}</select></label>
    <label>Starts on<input name="starts_on" type="date" required defaultValue={defaultStart} /></label>
    {!plans.length && <div className="inline-hint">Create an active membership plan before assigning a membership.</div>}
    <div className="modal-actions"><button type="button" className="button button-secondary" onClick={onCancel}>Cancel</button><button className="button button-primary" disabled={busy || plans.length === 0}>{busy ? 'Saving…' : 'Save membership'}<CreditCard size={15} /></button></div>
  </form>
}

function CredentialCard({ memberName, value }: { memberName: string; value: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }
  return <div className="credential-card">
    <p>Present this QR code at the gym for a quick check-in.</p>
    <div className="credential-qr"><QRCodeSVG value={value} size={210} level="M" includeMargin /></div>
    <strong>{memberName}</strong>
    <label className="credential-value">QR credential<input value={value} readOnly onFocus={(event) => event.currentTarget.select()} /></label>
    <button className="button button-secondary credential-copy" onClick={() => void copy()}><Copy size={15} />{copied ? 'Copied' : 'Copy credential'}</button>
    <div className="credential-warning"><ShieldAlert size={14} /> Treat this code like a key. Anyone with it can present it to staff.</div>
  </div>
}

function CheckInPanel({ members, onManual, onQr }: {
  members: Member[]; onManual: (id: string) => Promise<void>; onQr: (credential: string) => Promise<void>
}) {
  const [tab, setTab] = useState<'scan' | 'search'>('scan')
  const [query, setQuery] = useState('')
  const [credential, setCredential] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [camera, setCamera] = useState(false)
  const filtered = members.filter((member) => `${member.first_name} ${member.last_name} ${member.email ?? ''}`.toLowerCase().includes(query.toLowerCase()))

  const submitQr = useCallback(async (value: string) => {
    setBusy(true)
    setError('')
    try { await onQr(value.trim()) }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'The code could not be checked in.') }
    finally { setBusy(false) }
  }, [onQr])

  useEffect(() => {
    if (!camera) return
    let stopped = false
    let scanner: import('html5-qrcode').Html5Qrcode | null = null
    void import('html5-qrcode').then(({ Html5Qrcode }) => {
      if (stopped) return
      scanner = new Html5Qrcode('qr-reader')
      return scanner.start({ facingMode: 'environment' }, { fps: 10, qrbox: { width: 220, height: 220 } }, (value) => {
        if (stopped) return
        stopped = true
        setCamera(false)
        void submitQr(value)
      }, () => undefined)
    }).catch((cause: unknown) => {
      setError(cause instanceof Error ? cause.message : 'Camera could not be started. Use the manual lookup instead.')
      setCamera(false)
    })
    return () => { stopped = true; if (scanner) void scanner.stop().catch(() => undefined) }
  }, [camera, submitQr])

  return <div className="checkin-panel">
    <div className="checkin-tabs"><button className={tab === 'scan' ? 'tab-active' : ''} onClick={() => { setTab('scan'); setError('') }}><QrCode size={15} /> Scan QR</button><button className={tab === 'search' ? 'tab-active' : ''} onClick={() => { setTab('search'); setCamera(false); setError('') }}><Search size={15} /> Find member</button></div>
    {tab === 'scan' ? <div className="scanner-content">
      <div className={`scanner-frame ${camera ? 'scanner-live' : ''}`}><div id="qr-reader" />{!camera && <div className="scanner-placeholder"><div className="scan-icon"><QrCode size={28} /></div><strong>Ready to scan</strong><span>Use your camera or enter a QR value.</span><button className="button button-secondary button-small" onClick={() => setCamera(true)}>Open camera</button></div>}</div>
      <div className="or-divider"><span>OR ENTER QR VALUE</span></div>
      <form className="qr-entry" onSubmit={(event) => { event.preventDefault(); void submitQr(credential) }}><input value={credential} onChange={(event) => setCredential(event.target.value)} placeholder="Paste or type the member's QR value" autoComplete="off" /><button className="button button-primary button-small" disabled={busy || !credential}>{busy ? 'Checking…' : 'Check in'}</button></form>
    </div> : <div className="member-picker"><label className="search-field"><Search size={16} /><input autoFocus value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search by name or email" /></label><div className="picker-list">{filtered.slice(0, 8).map((member) => <div className="picker-row" key={member.id}><Avatar first={member.first_name} last={member.last_name} /><span><strong>{member.first_name} {member.last_name}</strong><small>{member.email || 'Gym member'}</small></span><button className="button button-secondary button-small" onClick={() => void onManual(member.id)}><Check size={14} /> Check in</button></div>)}{filtered.length === 0 && <div className="mini-empty">No member found. Try a different search.</div>}</div></div>}
    {error && <div className="form-error checkin-error" role="alert">{error}</div>}
    <div className="checkin-foot"><ShieldAlert size={14} /> Only active members with a current membership can check in.</div>
  </div>
}

export default App
