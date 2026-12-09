import { useState, type FormEvent } from 'react'
import { Dumbbell, UserRound } from 'lucide-react'
import { readMemberInvitation } from './memberInvitationLink'

export function MemberInvitation({ email, onAccept }: {
  email: string
  onAccept: (input: { email: string; token: string; password: string; display_name: string }) => Promise<void>
}) {
  const invitation = readMemberInvitation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!invitation) {
      setError('This invitation link is incomplete. Ask your gym to send a new one.')
      return
    }
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      await onAccept({
        email,
        token: invitation.token,
        password: String(form.get('password')),
        display_name: String(form.get('display_name') ?? ''),
      })
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not accept this invitation.')
    } finally {
      setBusy(false)
    }
  }

  return <main className="auth-page">
    <section className="auth-card">
      <div className="auth-brand"><span className="brand-mark"><Dumbbell size={19} /></span><strong>formwell</strong></div>
      <div className="auth-heading"><div className="auth-icon"><UserRound size={20} /></div><h1>Join your gym</h1><p>Create a member account or connect your existing account.</p></div>
      <form className="auth-form" onSubmit={(event) => void submit(event)}>
        <label>Email address<input type="email" value={email} readOnly /></label>
        <label>Name <span className="auth-optional">(for new accounts)</span><input name="display_name" autoComplete="name" /></label>
        <label>Password<input name="password" type="password" minLength={12} required autoComplete="new-password" /></label>
        {error && <div className="form-error" role="alert">{error}</div>}
        <button className="button button-primary auth-submit" disabled={busy}>{busy ? 'Connecting…' : 'Accept invitation'}</button>
      </form>
      <p className="auth-terms">Existing account? Use your current password to connect this member profile.</p>
    </section>
  </main>
}
