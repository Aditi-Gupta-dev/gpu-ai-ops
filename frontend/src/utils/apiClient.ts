import { AuthTokensResponse } from '../types/api';

const TOKEN_STORAGE_KEY = 'cw_ai_ops_tokens';

export function getStoredTokens(): AuthTokensResponse | null {
  try {
    const raw = localStorage.getItem(TOKEN_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as AuthTokensResponse) : null;
  } catch {
    return null;
  }
}

export function setStoredTokens(tokens: AuthTokensResponse | null): void {
  if (tokens) {
    localStorage.setItem(TOKEN_STORAGE_KEY, JSON.stringify(tokens));
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

async function tryRefreshToken(): Promise<AuthTokensResponse | null> {
  const current = getStoredTokens();
  if (!current?.refresh_token) return null;
  const res = await fetch('/api/auth/refresh', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token: current.refresh_token }),
  });
  if (!res.ok) {
    setStoredTokens(null);
    return null;
  }
  const updated = (await res.json()) as AuthTokensResponse;
  setStoredTokens(updated);
  return updated;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  retryOnAuth = true
): Promise<T> {
  const tokens = getStoredTokens();
  const headers = new Headers(options.headers || {});
  if (!headers.has('Content-Type') && options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  if (tokens?.access_token) {
    headers.set('Authorization', `Bearer ${tokens.access_token}`);
  }

  const res = await fetch(path, { ...options, headers });
  if (res.status === 401 && retryOnAuth && tokens?.refresh_token) {
    const refreshed = await tryRefreshToken();
    if (refreshed) {
      return apiFetch<T>(path, options, false);
    }
  }

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) detail = String(errBody.detail);
    } catch {
      // ignore json parse error
    }
    throw new Error(detail);
  }

  return (await res.json()) as T;
}

export async function apiDownloadFile(path: string, filename: string): Promise<void> {
  const tokens = getStoredTokens();
  const headers = new Headers();
  if (tokens?.access_token) {
    headers.set('Authorization', `Bearer ${tokens.access_token}`);
  }
  const res = await fetch(path, { headers });
  if (!res.ok) {
    throw new Error(`Download failed (${res.status})`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
