import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import ChatMessage from '../components/ChatMessage'
import { ChartCard } from '../components/charts'
import { SeverityBadge, StatusBadge, fmtHours, fmtPct, toDate } from '../components/ui'
import { parseSseBlock } from '../services/api'

vi.mock('../services/api', async (orig) => {
  const actual = await orig()
  return {
    ...actual,
    streamChat: vi.fn(),
    api: {
      chatHistory: vi.fn().mockResolvedValue([]),
      conversation: vi.fn(),
      incident: vi.fn(),
      investigation: vi.fn(),
      dashboard: vi.fn(),
      approvals: vi.fn().mockResolvedValue([]),
      health: vi.fn().mockResolvedValue({}),
      approve: vi.fn(),
      reject: vi.fn(),
    },
  }
})
const { api, streamChat } = await import('../services/api')

const investigationMessage = {
  id: 2, role: 'assistant', conversation_id: 'CONV-1', created_at: '2026-12-19T10:00:00', content: '**Incident ID:** INC-1006\n\n### Likely root cause\nFirewall change [RB-001]',
  meta: {
    type: 'investigation', incident_id: 'INC-1006', investigation_id: 'INV-0001', llm_mode: 'ollama',
    confidence: { score: 0.76, level: 'High', explanation: 'Retrieval strength 0.74' },
    approvals: [{ id: 'APR-0001', action_title: 'Restore firewall rule', risk_level: 'High', status: 'pending', procedure_id: 'RES-003' }],
    sources: [{ chunk_id: 'RB-001::2', doc_id: 'RB-001', title: 'Oracle Connectivity Runbook', source_type: 'runbook', section: 'Diagnosis Steps', score: 0.78, excerpt: 'lsnrctl status' }],
    notes: [], warnings: [],
  },
}

describe('formatting helpers', () => {
  it('formats percentages and hours', () => {
    expect(fmtPct(0.9167)).toBe('92%')
    expect(fmtPct(null)).toBe('—')
    expect(fmtHours(0.5)).toBe('30m')
    expect(fmtHours(7.92)).toBe('7.9h')
  })
  it('treats naive backend timestamps as UTC', () => {
    expect(toDate('2026-12-19T10:00:00').toISOString()).toBe('2026-12-19T10:00:00.000Z')
  })
})

describe('badges', () => {
  it('shows severity and status as text, not colour alone', () => {
    render(<><SeverityBadge value="Critical" /><StatusBadge value="Awaiting Approval" /></>)
    expect(screen.getByText('Critical')).toBeInTheDocument()
    expect(screen.getByText('Awaiting Approval')).toHaveClass('st-Awaiting-Approval')
  })
})

describe('SSE parser', () => {
  it('parses event name and JSON data', () => {
    const onEvent = vi.fn()
    parseSseBlock('event: progress\ndata: {"node":"retrieve_knowledge","label":"Searching"}', onEvent)
    expect(onEvent).toHaveBeenCalledWith('progress', { node: 'retrieve_knowledge', label: 'Searching' })
  })
})

describe('ChatMessage', () => {
  it('renders the investigation, confidence, sources and approval actions', async () => {
    const onDecide = vi.fn()
    render(<MemoryRouter><ChatMessage message={investigationMessage} onDecide={onDecide} liveApprovals={{}} /></MemoryRouter>)
    expect(screen.getByRole('link', { name: /Incident INC-1006/ })).toBeInTheDocument()
    expect(screen.getByText('High confidence')).toBeInTheDocument()
    expect(screen.getByRole('meter')).toHaveAttribute('aria-valuenow', '76')
    await userEvent.click(screen.getByText(/Retrieved knowledge sources/))
    expect(screen.getByText('Oracle Connectivity Runbook')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Approve/ }))
    expect(onDecide).toHaveBeenCalledWith(investigationMessage.meta.approvals[0], 'approve')
  })

  it('hides approval buttons once the action is decided', () => {
    render(<MemoryRouter><ChatMessage message={investigationMessage} onDecide={() => {}}
      liveApprovals={{ 'APR-0001': { status: 'rejected' } }} /></MemoryRouter>)
    expect(screen.queryByRole('button', { name: /Approve/ })).not.toBeInTheDocument()
    expect(screen.getByText('rejected')).toBeInTheDocument()
  })

  it('labels extractive fallback answers', () => {
    const msg = { ...investigationMessage, meta: { ...investigationMessage.meta, llm_mode: 'extractive_fallback', approvals: [] } }
    render(<MemoryRouter><ChatMessage message={msg} onDecide={() => {}} /></MemoryRouter>)
    expect(screen.getByText('extractive mode')).toBeInTheDocument()
  })
})

describe('ChartCard', () => {
  it('offers a table view of the chart data', async () => {
    render(<ChartCard title="By severity" rows={[{ severity: 'High', count: 3 }]} columns={[{ key: 'severity', label: 'Severity' }, { key: 'count', label: 'Incidents' }]}>
      <div>chart</div></ChartCard>)
    await userEvent.click(screen.getByRole('button', { name: /Table/ }))
    expect(screen.getByRole('table')).toBeInTheDocument()
    expect(screen.getByText('3')).toBeInTheDocument()
  })
  it('shows an empty state without data', () => {
    render(<ChartCard title="Empty" rows={[]} empty="No decisions yet." />)
    expect(screen.getByText('No decisions yet.')).toBeInTheDocument()
  })
})

describe('Chat page', () => {
  beforeEach(() => { vi.clearAllMocks(); api.chatHistory.mockResolvedValue([]) })

  it('sends with Enter, shows progress, and renders the streamed answer', async () => {
    const { default: Chat } = await import('../pages/Chat')
    let release
    streamChat.mockImplementation(async ({ onEvent }) => {
      onEvent('conversation', { conversation_id: 'CONV-1', title: 't' })
      onEvent('user_message', { id: 1, role: 'user', content: 'ORA-12170 on payment app', created_at: '2026-12-19T10:00:00', meta: {} })
      onEvent('progress', { node: 'retrieve_knowledge', label: 'Searching runbooks and procedures', elapsed: 1.2 })
      await new Promise((r) => { release = r })
      onEvent('assistant_message', { ...investigationMessage })
    })
    api.conversation.mockResolvedValue({ id: 'CONV-1', title: 'INC-1006', messages: [] })
    api.incident.mockResolvedValue({ id: 'INC-1006', title: 'Payment DB timeouts', status: 'Awaiting Approval', severity: 'High',
      application: 'Payment Processing', error_codes: ['ORA-12170'], investigations: [], approvals: [] })

    render(<MemoryRouter initialEntries={['/chat']}><Routes><Route path="/chat" element={<Chat />} /><Route path="/chat/:conversationId" element={<Chat />} /></Routes></MemoryRouter>)
    const box = screen.getByLabelText('Message')
    await userEvent.type(box, 'ORA-12170 on payment app{Enter}')
    expect(await screen.findByText('Searching runbooks and procedures')).toBeInTheDocument()
    expect(screen.getByLabelText('AI is working')).toBeInTheDocument()
    release()
    expect(await screen.findByText('High confidence')).toBeInTheDocument()
    expect(streamChat).toHaveBeenCalledWith(expect.objectContaining({ message: 'ORA-12170 on payment app' }))
    await waitFor(() => expect(api.incident).toHaveBeenCalledWith('INC-1006'))
  })

  it('shows a clear error when the backend is unreachable', async () => {
    const { default: Chat } = await import('../pages/Chat')
    streamChat.mockRejectedValue(new Error('Cannot reach the backend API. Is FastAPI running on port 8000?'))
    render(<MemoryRouter initialEntries={['/chat']}><Routes><Route path="/chat" element={<Chat />} /></Routes></MemoryRouter>)
    await userEvent.type(screen.getByLabelText('Message'), 'hello{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot reach the backend API')
    expect(screen.getByLabelText('Message')).toHaveValue('hello')  // input restored for retry
  })
})
