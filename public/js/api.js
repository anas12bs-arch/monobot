/* Monobot REST & SSE Client */

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export async function api(path, options = {}) {
  const opts = {
    credentials: 'same-origin',
    headers: {
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...(options.headers || {}),
    },
    ...options,
  };
  if (opts.body && typeof opts.body !== 'string') {
    opts.body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, opts);
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('application/json') ? await res.json() : null;
  if (!res.ok) {
    throw new ApiError(res.status, (data && (data.error || data.detail)) || `HTTP ${res.status}`);
  }
  return data;
}

export function connectStream(onUpdate) {
  let es = null;
  let timer = null;
  let closed = false;

  function open() {
    if (closed) return;
    es = new EventSource('/api/stream');
    es.addEventListener('update', (ev) => {
      try {
        const d = JSON.parse(ev.data);
        onUpdate(d.version);
      } catch {
        onUpdate();
      }
    });
    es.onerror = () => {
      es.close();
      if (!closed) {
        clearTimeout(timer);
        timer = setTimeout(open, 3500);
      }
    };
  }

  open();
  return () => {
    closed = true;
    clearTimeout(timer);
    if (es) es.close();
  };
}
