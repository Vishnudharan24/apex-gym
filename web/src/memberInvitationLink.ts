export function readMemberInvitation() {
  const hash = window.location.hash
  if (!hash.startsWith('#member-invite?')) return null
  const params = new URLSearchParams(hash.slice('#member-invite?'.length))
  const token = params.get('token')
  const email = params.get('email')
  return token && email ? { token, email } : null
}
