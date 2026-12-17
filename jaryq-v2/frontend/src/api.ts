export interface UserInfo {
  id: number;
  email: string;
  first_name: string;
  middle_name: string;
  last_name: string;
  full_name: string;
  phone: string;
  notify_email?: string;
  timezone: string;
  telegram_id: number | null;
  role_id: number;
  role_code: string;
  role_name: string;
  is_active: boolean;
  permissions: Record<string, boolean>;
}

export function escapeHtml(raw: unknown): string {
  return String(raw ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function authMediaUrl(path: string): string {
  if (!path) return '';
  const token = getToken();
  if (!token || !path.startsWith('/uploads/')) return path;
  const sep = path.includes('?') ? '&' : '?';
  return `${path}${sep}token=${encodeURIComponent(token)}`;
}

const TOKEN_KEY = 'jaryq_v2_token';
const USER_KEY = 'jaryq_v2_user';

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setAuthSession(token: string, user: UserInfo) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearAuthSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export function getStoredUser(): UserInfo | null {
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

export function hasPerm(user: UserInfo | null, perm: string): boolean {
  if (!user) return false;
  if (user.role_code === 'admin') return true;
  return Boolean(user.permissions?.[perm]);
}

export async function apiFetch<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const resp = await fetch(path, { ...options, headers, cache: 'no-store' });
  const isLoginReq = path.startsWith('/api/auth/login');
  if (resp.status === 401 && !isLoginReq) {
    clearAuthSession();
    if (window.location.pathname !== '/') {
      window.location.href = '/';
    } else {
      window.location.reload();
    }
    throw new Error('Сессия истекла, войдите снова');
  }
  if (!resp.ok) {
    let msg = `Ошибка ${resp.status}`;
    try {
      const errJson = await resp.json();
      if (errJson.detail) msg = errJson.detail;
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return resp.json();
}

export async function downloadWithAuth(url: string) {
  const token = getToken();
  const headers = new Headers();
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const resp = await fetch(url, { headers, cache: 'no-store' });
  if (!resp.ok) {
    let errMsg = `Ошибка выгрузки (${resp.status})`;
    try {
      const errJson = await resp.json();
      if (errJson?.detail) errMsg = errJson.detail;
    } catch {
      // ignore
    }
    throw new Error(errMsg);
  }
  const blob = await resp.blob();
  const cd = resp.headers.get('Content-Disposition') || '';
  const isInlinePdf = cd.toLowerCase().includes('inline') && blob.type === 'application/pdf';
  const match = cd.match(/filename="?([^";]+)"?/i);
  const filename = match ? match[1] : (blob.type === 'application/pdf' ? 'report.pdf' : 'report.xlsx');
  const blobUrl = URL.createObjectURL(blob);

  if (isInlinePdf) {
    window.open(blobUrl, '_blank');
    window.setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
  } else {
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(blobUrl), 10000);
  }
}

export function connectRealtimeWs(onEvent: (type: string, data: any) => void): () => void {
  let ws: WebSocket | null = null;
  let closedByApp = false;
  let hasConnectedOnce = false;
  let retryTimer: number | undefined;
  let pingInterval: number | undefined;
  let pongTimer: number | undefined;

  const clearTimers = () => {
    if (retryTimer !== undefined) {
      window.clearTimeout(retryTimer);
      retryTimer = undefined;
    }
    if (pingInterval !== undefined) {
      window.clearInterval(pingInterval);
      pingInterval = undefined;
    }
    if (pongTimer !== undefined) {
      window.clearTimeout(pongTimer);
      pongTimer = undefined;
    }
  };

  const sendPing = (timeoutMs = 6000) => {
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    if (pongTimer !== undefined) return;
    try {
      ws.send('ping');
      pongTimer = window.setTimeout(() => {
        pongTimer = undefined;
        try {
          ws?.close();
        } catch {
          // ignore
        }
      }, timeoutMs);
    } catch {
      try {
        ws.close();
      } catch {
        // ignore
      }
    }
  };

  const scheduleReconnect = (delayMs = 3000) => {
    if (closedByApp || retryTimer !== undefined) return;
    retryTimer = window.setTimeout(() => {
      retryTimer = undefined;
      connect();
    }, delayMs);
  };

  const connect = () => {
    const token = getToken();
    if (!token || closedByApp) return;
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
      return;
    }
    clearTimers();
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(`${proto}//${window.location.host}/ws?token=${encodeURIComponent(token)}`);
    ws = socket;

    socket.onopen = () => {
      if (ws !== socket || closedByApp) return;
      if (hasConnectedOnce) {
        onEvent('ws_reconnected', {});
      }
      hasConnectedOnce = true;
      pingInterval = window.setInterval(() => sendPing(6000), 20000);
    };

    socket.onmessage = (ev) => {
      if (pongTimer !== undefined) {
        window.clearTimeout(pongTimer);
        pongTimer = undefined;
      }
      try {
        const parsed = JSON.parse(ev.data);
        if (parsed?.type === 'pong') return;
        if (parsed?.type) onEvent(parsed.type, parsed.data);
      } catch {
        // ignore malformed
      }
    };

    socket.onerror = () => {
      try {
        socket.close();
      } catch {
        // ignore
      }
    };

    socket.onclose = () => {
      if (ws === socket) {
        ws = null;
      }
      clearTimers();
      scheduleReconnect(3000);
    };
  };

  const handleWakeup = () => {
    if (closedByApp) return;
    if (document.visibilityState === 'hidden') return;
    if (ws && ws.readyState === WebSocket.OPEN) {
      sendPing(4000);
    } else if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) {
      clearTimers();
      connect();
    }
  };

  document.addEventListener('visibilitychange', handleWakeup);
  window.addEventListener('online', handleWakeup);

  connect();
  return () => {
    closedByApp = true;
    document.removeEventListener('visibilitychange', handleWakeup);
    window.removeEventListener('online', handleWakeup);
    clearTimers();
    ws?.close();
    ws = null;
  };
}
