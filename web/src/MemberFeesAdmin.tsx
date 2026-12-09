import { useCallback, useEffect, useState } from 'react'
import { Check, CreditCard } from 'lucide-react'
import { api, type Page } from './api'

type Fee = {
  id: string
  amount_minor: number
  currency: string
  due_on: string
  status: string
  payment: { paid_at: string; payment_method: string; reference?: string | null } | null
}
type FeeAudit = { id: string; action: string; before: Record<string, unknown> | null; after: Record<string, unknown>; created_at: string }
type MemberRef = { id: string; first_name: string; last_name: string }

function money(amount: number, currency: string) {
  return new Intl.NumberFormat(undefined, { style: 'currency', currency }).format(amount / 100)
}

export function MemberFeesAdmin({ gymId, member, onClose, onNotice }: {
  gymId: string
  member: MemberRef
  onClose: () => void
  onNotice: (message: string) => void
}) {
  const [fees, setFees] = useState<Fee[]>([])
  const [amounts, setAmounts] = useState<Record<string, string>>({})
  const [dueDates, setDueDates] = useState<Record<string, string>>({})
  const [history, setHistory] = useState<Record<string, FeeAudit[]>>({})
  const [method, setMethod] = useState('cash')
  const [error, setError] = useState('')
  const load = useCallback(async () => setFees((await api<Page<Fee>>(`/gyms/${gymId}/members/${member.id}/fees`)).items), [gymId, member.id])
  useEffect(() => {
    let active = true
    void api<Page<Fee>>(`/gyms/${gymId}/members/${member.id}/fees`).then((result) => {
      if (active) setFees(result.items)
    }).catch((cause: unknown) => {
      if (active) setError(cause instanceof Error ? cause.message : 'Could not load fee records.')
    })
    return () => { active = false }
  }, [gymId, member.id])

  const recordPayment = async (fee: Fee) => {
    setError('')
    try {
      await api(`/gyms/${gymId}/members/${member.id}/fees/${fee.id}/payments`, {
        method: 'POST',
        body: JSON.stringify({
          amount_minor: fee.status === 'untracked' ? Math.round(Number(amounts[fee.id]) * 100) : undefined,
          payment_method: method,
        }),
      })
      await load()
      onNotice('Payment recorded.')
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not record payment.') }
  }

  const updateFee = async (fee: Fee, status?: 'due' | 'void') => {
    setError('')
    try {
      await api(`/gyms/${gymId}/members/${member.id}/fees/${fee.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          amount_minor: amounts[fee.id] === undefined ? undefined : Math.round(Number(amounts[fee.id]) * 100),
          due_on: dueDates[fee.id] || undefined,
          status,
        }),
      })
      await load()
      onNotice(status === 'void' ? 'Fee voided.' : 'Fee updated.')
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not update this fee.') }
  }

  const loadHistory = async (fee: Fee) => {
    try {
      const result = await api<{ items: FeeAudit[] }>(`/gyms/${gymId}/members/${member.id}/fees/${fee.id}/history`)
      setHistory((current) => ({ ...current, [fee.id]: result.items }))
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not load fee history.') }
  }

  return <div className="fees-admin">
    <div className="fees-admin-title"><div><CreditCard size={17} /><strong>Fee ledger · {member.first_name} {member.last_name}</strong></div><button className="text-button" onClick={onClose}>Close</button></div>
    {error && <div className="form-error" role="alert">{error}</div>}
    {fees.length ? fees.map((fee) => <article className="fee-admin-row" key={fee.id}>
      <div><strong>{money(fee.amount_minor, fee.currency)}</strong><span>Due {fee.due_on} · {fee.status}</span></div>
      {fee.status !== 'paid' && fee.status !== 'void' && <div className="fee-admin-controls">
        <input aria-label="Fee amount" type="number" min="0" step="0.01" value={amounts[fee.id] ?? (fee.amount_minor / 100).toFixed(2)} onChange={(event) => setAmounts((current) => ({ ...current, [fee.id]: event.target.value }))} />
        <input aria-label="Fee due date" type="date" value={dueDates[fee.id] ?? fee.due_on} onChange={(event) => setDueDates((current) => ({ ...current, [fee.id]: event.target.value }))} />
        <button className="button button-secondary button-small" disabled={fee.status === 'untracked' && !amounts[fee.id]} onClick={() => void updateFee(fee, fee.status === 'untracked' ? 'due' : undefined)}>Save</button>
        <button className="text-button" onClick={() => void updateFee(fee, 'void')}>Void</button>
        <select aria-label="Payment method" value={method} onChange={(event) => setMethod(event.target.value)}><option value="cash">Cash</option><option value="card">Card</option><option value="bank_transfer">Bank transfer</option><option value="other">Other</option></select>
        <button className="button button-secondary button-small" disabled={fee.status === 'untracked' && !amounts[fee.id]} onClick={() => void recordPayment(fee)}><Check size={14} /> Mark paid</button>
      </div>}
      {fee.payment && <span className="fee-payment-detail">Paid by {fee.payment.payment_method} · {fee.payment.paid_at.slice(0, 10)}</span>}
      <button className="text-button fee-history-toggle" onClick={() => void loadHistory(fee)}>View audit history</button>
      {history[fee.id]?.map((entry) => <div className="fee-audit-entry" key={entry.id}><strong>{entry.action.replaceAll('_', ' ')}</strong><span>{entry.created_at.slice(0, 16).replace('T', ' ')}</span></div>)}
    </article>) : <div className="mini-empty">No fees recorded for this member.</div>}
  </div>
}
