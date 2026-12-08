const SESSION_RENEWAL_MARGIN_MS = 120_000;

export function createApiSessionClient({
  apiBase,
  fetchImpl,
  getBootstrapToken,
  enabled,
  now = () => Date.now(),
}) {
  let expiresAt = 0;
  let pending = null;
  const sessionUrl = `${apiBase.replace(/\/+$/, "")}/auth/session`;

  async function updateExpiration(response) {
    const body = await response.json();
    if (!Number.isInteger(body.expires_in) || body.expires_in <= 0) {
      throw new Error("The local API returned an invalid session lifetime.");
    }
    expiresAt = now() + body.expires_in * 1000;
  }

  async function createSession() {
    const token = await getBootstrapToken();
    if (typeof token !== "string" || !/^[0-9a-f]{64}$/.test(token)) {
      throw new Error("The desktop API credential is invalid.");
    }
    const response = await fetchImpl(sessionUrl, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
      credentials: "include",
    });
    if (!response.ok) {
      throw new Error(`Local API session bootstrap failed (${response.status}).`);
    }
    await updateExpiration(response);
  }

  async function renewSession() {
    const response = await fetchImpl(`${sessionUrl}/renew`, {
      method: "POST",
      credentials: "include",
    });
    if (response.status === 401) {
      expiresAt = 0;
      await createSession();
      return;
    }
    if (!response.ok) {
      throw new Error(`Local API session renewal failed (${response.status}).`);
    }
    await updateExpiration(response);
  }

  async function ensure(forceBootstrap = false) {
    if (!enabled()) return;
    if (!forceBootstrap && expiresAt > now() + SESSION_RENEWAL_MARGIN_MS) return;
    if (pending) return pending;

    pending = (async () => {
      if (forceBootstrap || expiresAt <= now()) {
        expiresAt = 0;
        await createSession();
      } else {
        await renewSession();
      }
    })().finally(() => {
      pending = null;
    });
    return pending;
  }

  async function fetchWithSession(input, init = {}) {
    await ensure();
    const request = { ...init, credentials: "include" };
    const response = await fetchImpl(input, request);
    if (!enabled() || response.status !== 401) return response;

    expiresAt = 0;
    await ensure(true);
    return fetchImpl(input, request);
  }

  async function revoke() {
    if (!enabled() || expiresAt === 0) return;
    let response;
    try {
      response = await fetchImpl(sessionUrl, {
        method: "DELETE",
        credentials: "include",
        keepalive: true,
      });
    } finally {
      expiresAt = 0;
    }
    if (response.status !== 401 && !response.ok) {
      throw new Error(`Local API session revocation failed (${response.status}).`);
    }
  }

  return { ensure, fetch: fetchWithSession, revoke };
}
