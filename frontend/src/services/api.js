// REST client for the FastAPI backend. In development Vite proxies /api and /health to :8000.
const BASE = import.meta.env.VITE_API_BASE || ''

export class ApiError extends Error {
  constructor(message, status, details) {
    super(message)
    this.status = status
    this.details = details
  }
}

async function request(path, { method = 'GET', body, form, signal } = {}) {
  const opts = { method, signal, headers: {} }
  if (form) opts.body = form
  else if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json'
    opts.body = JSON.stringify(body)
  }
  let res
  try {
    res = await fetch(`${BASE}${path}`, opts)
  } catch (e) {
    if (e.name === 'AbortError') throw e
    throw new ApiError('Cannot reach the backend API. Is FastAPI running on port 8000?', 0)
  }
  if (res.status === 204) return null
  const text = await res.text()
  const data = text ? safeJson(text) : null
  if (!res.ok) {
    const detail = data?.errors?.map((e) => `${e.field}: ${e.message}`).join('; ') || data?.detail || res.statusText
    throw new ApiError(typeof detail === 'string' ? detail : JSON.stringify(detail), res.status, data)
  }
  return data
}

function safeJson(text) {
  try { return JSON.parse(text) } catch { return { detail: text } }
}

function qs(params = {}) {
  const p = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') p.append(k, v) })
  const s = p.toString()
  return s ? `?${s}` : ''
}

/**
 * Stream a chat turn over Server-Sent Events (POST, so EventSource cannot be used).
 * Calls onEvent(eventName, data) for: conversation, user_message, progress, assistant_message, error.
 */
export async function streamChat({ message, conversationId, onEvent, signal }) {
  let res
  try {
    res = await fetch(`${BASE}/api/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, conversation_id: conversationId || null }),
      signal,
    })
  } catch (e) {
    if (e.name === 'AbortError') throw e
    throw new ApiError('Cannot reach the backend API. Is FastAPI running on port 8000?', 0)
  }
  if (!res.ok || !res.body) {
    const data = safeJson(await res.text())
    throw new ApiError(data?.detail || data?.errors?.[0]?.message || res.statusText, res.status)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let idx
    while ((idx = buffer.indexOf('\n\n')) !== -1) {
      const raw = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      parseSseBlock(raw, onEvent)
    }
  }
  if (buffer.trim()) parseSseBlock(buffer, onEvent)
}

export function parseSseBlock(raw, onEvent) {
  let event = 'message'
  const dataLines = []
  raw.split('\n').forEach((line) => {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart())
  })
  if (!dataLines.length) return
  onEvent(event, safeJson(dataLines.join('\n')))
}

export const api = {
  health: () => request('/health'),
  dashboard: (filters) => request(`/api/dashboard${qs(filters)}`),
  analytics: () => request('/api/analytics'),
  evaluation: () => request('/api/evaluation'),

  chatHistory: () => request('/api/chat/history'),
  conversation: (id) => request(`/api/chat/${id}`),
  sendChat: (message, conversationId) => request('/api/chat', { method: 'POST', body: { message, conversation_id: conversationId } }),
  clearConversation: (id) => request(`/api/chat/${id}/clear`, { method: 'POST' }),
  deleteConversation: (id) => request(`/api/chat/${id}`, { method: 'DELETE' }),

  incidents: (params) => request(`/api/incidents${qs(params)}`),
  incident: (id) => request(`/api/incidents/${id}`),
  createIncident: (body) => request('/api/incidents', { method: 'POST', body }),
  updateIncident: (id, body) => request(`/api/incidents/${id}`, { method: 'PUT', body }),

  investigations: (params) => request(`/api/investigations${qs(params)}`),
  investigation: (id) => request(`/api/investigations/${id}`),
  startInvestigation: (incidentId) => request('/api/investigations', { method: 'POST', body: { incident_id: incidentId } }),

  knowledge: (params) => request(`/api/knowledge${qs(params)}`),
  knowledgeDoc: (id) => request(`/api/knowledge/${id}`),
  sourceTypes: () => request('/api/knowledge/source-types'),
  searchKnowledge: (body) => request('/api/knowledge/search', { method: 'POST', body }),
  reindex: () => request('/api/knowledge/reindex', { method: 'POST' }),
  uploadKnowledge: (form) => request('/api/knowledge/upload', { method: 'POST', form }),
  deleteKnowledge: (id) => request(`/api/knowledge/${id}`, { method: 'DELETE' }),

  approvals: (params) => request(`/api/approvals${qs(params)}`),
  approve: (id, approver, comment) => request(`/api/approvals/${id}/approve`, { method: 'POST', body: { approver, comment } }),
  reject: (id, approver, comment) => request(`/api/approvals/${id}/reject`, { method: 'POST', body: { approver, comment } }),

  settings: () => request('/api/settings'),
  updateSettings: (body) => request('/api/settings', { method: 'PUT', body }),
  audit: (limit = 100) => request(`/api/audit?limit=${limit}`),
}
