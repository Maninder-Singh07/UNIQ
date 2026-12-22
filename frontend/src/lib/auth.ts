/**
 * Per-user auth token plumbing — provider-agnostic scaffold.
 *
 * The backend already verifies OIDC JWTs via JWKS
 * (src/backend/core/security.py: current_user_id, env UNIQ_JWKS_URL).
 * The frontend only needs to attach `Authorization: Bearer <jwt>` to API
 * calls once a provider (Clerk or Supabase) is wired up.
 *
 * Until then no token getter is registered and every call behaves exactly
 * as before (anonymous demo flow) — this file adds no dependency, needs no
 * keys, and cannot break the build.
 *
 * Wiring Clerk later is one line inside a client component under
 * <ClerkProvider> (full steps in docs/DEPLOYMENT.md):
 *
 *   const { getToken } = useAuth();
 *   useEffect(() => { setAuthTokenGetter(() => getToken()); }, [getToken]);
 *
 * Supabase equivalent: () => supabase.auth.getSession()
 *   .then(({ data }) => data.session?.access_token ?? null)
 *
 * Tokens are short-lived (~60s for Clerk): the getter is called fresh on
 * every request, never cached here.
 */

type TokenGetter = () => Promise<string | null>;

let tokenGetter: TokenGetter | null = null;

export function setAuthTokenGetter(getter: TokenGetter | null): void {
  tokenGetter = getter;
}

export async function authHeaders(): Promise<Record<string, string>> {
  if (!tokenGetter) return {};
  try {
    const token = await tokenGetter();
    return token ? { Authorization: `Bearer ${token}` } : {};
  } catch {
    // Offline/expired session: send the request unauthenticated and let the
    // backend's 401 surface through the normal error path.
    return {};
  }
}
