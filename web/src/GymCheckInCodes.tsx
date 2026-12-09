import { useCallback, useEffect, useState } from 'react'
import { Printer, Plus, ShieldAlert, X } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { api } from './api'

type GymCode = { id: string; label: string; checkin_url: string; created_at: string; revoked_at: string | null }

export function GymCheckInCodes({ gymId, onNotice }: { gymId: string; onNotice: (message: string) => void }) {
  const [codes, setCodes] = useState<GymCode[]>([])
  const [label, setLabel] = useState('Main entrance')
  const [busy, setBusy] = useState(false)
  const load = useCallback(async () => setCodes((await api<{ items: GymCode[] }>(`/gyms/${gymId}/check-in-codes`)).items), [gymId])

  useEffect(() => {
    let active = true
    void api<{ items: GymCode[] }>(`/gyms/${gymId}/check-in-codes`).then((result) => {
      if (active) setCodes(result.items)
    }).catch((error: unknown) => {
      if (active) onNotice(error instanceof Error ? error.message : 'Could not load gym QR codes.')
    })
    return () => { active = false }
  }, [gymId, onNotice])

  const create = async () => {
    setBusy(true)
    try {
      await api(`/gyms/${gymId}/check-in-codes`, { method: 'POST', body: JSON.stringify({ label }) })
      await load()
      onNotice('Gym check-in QR created. Print and display it at the entrance.')
    } catch (error) {
      onNotice(error instanceof Error ? error.message : 'Could not create gym QR code.')
    } finally { setBusy(false) }
  }

  const revoke = async (id: string) => {
    try {
      await api(`/gyms/${gymId}/check-in-codes/${id}`, { method: 'DELETE' })
      await load()
      onNotice('Gym check-in QR revoked.')
    } catch (error) { onNotice(error instanceof Error ? error.message : 'Could not revoke gym QR code.') }
  }

  return <section className="page-content">
    <PageHeader eyebrow="MEMBER SELF CHECK-IN" title="Gym QR codes" description="Print these gym-specific codes and display them at your entrance. Members must sign in to check in." />
    <section className="panel gym-code-panel">
      <div className="table-toolbar"><div><div className="panel-title">Create a posted QR</div><div className="panel-subtitle">Anyone may scan it, but only an authenticated, eligible member can check in.</div></div></div>
      <div className="gym-code-create"><label>Location label<input value={label} onChange={(event) => setLabel(event.target.value)} maxLength={100} /></label><button className="button button-primary" disabled={busy || !label.trim()} onClick={() => void create()}><Plus size={16} /> Create code</button></div>
      <div className="gym-code-warning"><ShieldAlert size={15} /> Printed codes are static and can be copied. They do not prove physical presence.</div>
    </section>
    <div className="gym-code-grid">{codes.map((code) => <article className={`gym-code-card ${code.revoked_at ? 'gym-code-revoked' : ''}`} key={code.id}>
      <div className="gym-code-heading"><div><strong>{code.label}</strong><span>{code.revoked_at ? 'Revoked' : 'Active'}</span></div>{!code.revoked_at && <button className="icon-button" aria-label="Revoke code" onClick={() => void revoke(code.id)}><X size={17} /></button>}</div>
      {code.revoked_at ? <p>This QR no longer accepts check-ins.</p> : <><QRCodeSVG value={code.checkin_url} size={190} level="M" includeMargin /><button className="button button-secondary button-small no-print" onClick={() => window.print()}><Printer size={15} /> Print</button></>}
    </article>)}</div>
    {!codes.length && <div className="empty-table">No gym check-in codes yet.</div>}
  </section>
}

function PageHeader({ eyebrow, title, description }: { eyebrow: string; title: string; description: string }) {
  return <div className="page-header"><div><span className="page-eyebrow">{eyebrow}</span><h1>{title}</h1><p>{description}</p></div></div>
}
