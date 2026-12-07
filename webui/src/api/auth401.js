// Handler 401: azzera la chiave e porta a /login, tranne se ci siamo gia
// (cosi un 401 del login stesso resta un errore di form e non cicla).
export function gestisci401(router, auth) {
  return () => {
    auth.logout()
    if (router.currentRoute.value.path !== '/login') router.push('/login')
  }
}
