import { useEffect, useState } from 'react'
import { CheckCircle2, Save, XCircle } from 'lucide-react'
import { api } from '../services/api'
import { useApi, useApprover } from '../hooks/useApi'
import { ErrorNotice, Loading, Notice, fmtDate, toast } from '../components/ui'

const FIELDS = [
  { key: 'llm_model', label: 'LLM model (Ollama)', type: 'text', hint: 'e.g. llama3.1:8b, qwen2.5:14b. Pull it first: ollama pull <model>' },
  { key: 'embedding_model', label: 'Embedding model (Ollama)', type: 'text', hint: 'Changing it requires a re-index' },
  { key: 'llm_temperature', label: 'LLM temperature', type: 'number', step: 0.05, min: 0, max: 1.5 },
  { key: 'retrieval_top_k', label: 'Retrieval top-k', type: 'number', step: 1, min: 1, max: 20 },
  { key: 'relevance_threshold', label: 'Relevance threshold (hybrid)', type: 'number', step: 0.01, min: 0, max: 1, hint: 'Chunks scoring below are discarded' },
  { key: 'lexical_relevance_threshold', label: 'Relevance threshold (lexical fallback)', type: 'number', step: 0.01, min: 0, max: 1 },
  { key: 'hybrid_alpha', label: 'Hybrid weight of dense similarity', type: 'number', step: 0.05, min: 0, max: 1 },
  { key: 'chunk_size', label: 'Chunk size (characters)', type: 'number', step: 50, min: 200, max: 4000, hint: 'Requires re-index' },
  { key: 'chunk_overlap', label: 'Chunk overlap (characters)', type: 'number', step: 10, min: 0, max: 1000, hint: 'Requires re-index' },
  { key: 'min_confidence_for_remediation', label: 'Min confidence to propose remediation', type: 'number', step: 0.05, min: 0, max: 1 },
]

function Status({ ok, label, detail }) {
  return (
    <div className="row" style={{ alignItems: 'flex-start' }}>
      {ok ? <CheckCircle2 size={16} color="#12804a" /> : <XCircle size={16} color="#dc3c3d" />}
      <div><strong>{label}</strong><div className="subtle">{detail}</div></div>
    </div>
  )
}

export default function Settings() {
  const { data, error, loading, reload } = useApi(() => api.settings(), [])
  const audit = useApi(() => api.audit(50), [])
  const [form, setForm] = useState(null)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState(null)
  const [approver, setApprover] = useApprover()
  useEffect(() => { if (data && !form) setForm(data.runtime) }, [data, form])

  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    setSaveError(null)
    const changes = Object.fromEntries(Object.entries(form).filter(([k, v]) => v !== data.runtime[k]).map(([k, v]) => {
      const f = FIELDS.find((x) => x.key === k)
      return [k, f?.type === 'number' ? Number(v) : v]
    }))
    try {
      const res = await api.updateSettings(changes)
      toast(res.reindex_required ? 'Saved. Re-index the knowledge base to apply chunking/embedding changes.' : 'Settings saved.')
      setForm(res.runtime)
      reload(true)
    } catch (err) { setSaveError(err) } finally { setSaving(false) }
  }
  const s = data?.status
  return (
    <div className="stack">
      <div className="page-header"><div><h1>Settings</h1><p>Model configuration, retrieval tuning, system status and audit trail.</p></div></div>
      <ErrorNotice error={error} onRetry={reload} />
      {loading && !data && <Loading />}
      {data && form && (
        <div className="grid grid-3">
          <form className="card card-pad stack span-2" onSubmit={save} style={{ gap: 14 }}>
            <h2>Runtime configuration</h2>
            <div className="form-grid">
              {FIELDS.map((f) => (
                <div className="field" key={f.key}>
                  <label htmlFor={f.key}>{f.label}</label>
                  <input id={f.key} className="input" type={f.type} step={f.step} min={f.min} max={f.max} value={form[f.key]}
                    onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                  {f.hint && <span className="hint">{f.hint}</span>}
                </div>
              ))}
              <label className="row full" style={{ fontSize: 13 }}>
                <input type="checkbox" checked={!!form.allow_extractive_fallback} onChange={(e) => setForm({ ...form, allow_extractive_fallback: e.target.checked })} />
                Allow labelled extractive fallback when the LLM is unavailable (otherwise investigations fail with an error)
              </label>
            </div>
            {saveError && <ErrorNotice error={saveError} />}
            <div><button className="btn btn-primary" disabled={saving}><Save size={15} /> {saving ? 'Saving…' : 'Save settings'}</button></div>
          </form>
          <div className="stack">
            <div className="card card-pad stack" style={{ gap: 12 }}>
              <h2>System status</h2>
              <Status ok={s.ollama.llm_available} label={`LLM · ${data.runtime.llm_model}`} detail={s.ollama.llm_detail} />
              <Status ok={s.ollama.embedding_available} label={`Embeddings · ${data.runtime.embedding_model}`} detail={s.ollama.embedding_detail} />
              <Status ok={s.vector_index.usable} label="ChromaDB vector index" detail={s.vector_index.usable ? `${s.vector_index.manifest.chunks} chunks, built ${fmtDate(s.vector_index.manifest.built_at)}` : s.vector_index.detail} />
              <div className="subtle">Ollama: {data.static.ollama_base_url} · timeout {data.static.llm_timeout_seconds}s · context {data.static.llm_num_ctx} tokens</div>
              {!s.ollama.llm_available && <Notice kind="warn">Start Ollama (<code>ollama serve</code>) and pull the model (<code>ollama pull {data.runtime.llm_model}</code>).</Notice>}
            </div>
            <div className="card card-pad stack" style={{ gap: 10 }}>
              <h2>Demo identity</h2>
              <div className="field"><label htmlFor="me">Your name (used as approver)</label><input id="me" className="input" value={approver} onChange={(e) => setApprover(e.target.value)} /></div>
              <Notice>Authentication and role-based access control are documented production requirements and are not implemented in this demo.</Notice>
            </div>
          </div>
        </div>
      )}
      <div className="card">
        <div className="card-header"><h2>Audit log</h2><button className="toggle-link" onClick={() => audit.reload()}>Refresh</button></div>
        <div className="card-body table-wrap">
          {audit.data && (
            <table className="table">
              <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead>
              <tbody>{audit.data.map((a) => (
                <tr key={a.id}><td className="subtle nowrap">{fmtDate(a.created_at)}</td><td>{a.actor}</td><td className="mono">{a.action}</td>
                  <td className="mono">{a.entity_type}:{a.entity_id}</td><td className="subtle">{JSON.stringify(a.details)}</td></tr>
              ))}</tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  )
}
