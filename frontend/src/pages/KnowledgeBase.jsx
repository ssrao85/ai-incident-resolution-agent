import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { FileUp, RefreshCw, Search, Trash2 } from 'lucide-react'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { Drawer, ErrorNotice, Loading, Notice, SeverityBadge, StatusBadge, fmtDate, toast } from '../components/ui'

function UploadPanel({ types, onUploaded }) {
  const [file, setFile] = useState(null)
  const [meta, setMeta] = useState({ title: '', source_type: 'runbook', category: 'general', application: 'All' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [over, setOver] = useState(false)
  const inputRef = useRef(null)
  const submit = async (e) => {
    e.preventDefault()
    if (!file) return
    setBusy(true)
    setError(null)
    const form = new FormData()
    form.append('file', file)
    Object.entries(meta).forEach(([k, v]) => v && form.append(k, v))
    try {
      const docs = await api.uploadKnowledge(form)
      toast(`Indexed ${docs.map((d) => d.id).join(', ')} (${docs.reduce((n, d) => n + d.chunk_count, 0)} chunks)`)
      setFile(null)
      setMeta((m) => ({ ...m, title: '' }))
      onUploaded()
    } catch (err) { setError(err) } finally { setBusy(false) }
  }
  return (
    <form className="card card-pad stack" style={{ gap: 10 }} onSubmit={submit}>
      <h2>Upload document</h2>
      <div className={`dropzone ${over ? 'over' : ''}`} onClick={() => inputRef.current?.click()} role="button" tabIndex={0}
        onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); setFile(e.dataTransfer.files[0]) }}>
        <FileUp size={20} /><div>{file ? <strong>{file.name}</strong> : 'Drop a file or click to choose'}</div>
        <div className="subtle">.md, .txt, .pdf, or .json incident records · max 5 MB</div>
        <input ref={inputRef} type="file" hidden accept=".md,.markdown,.txt,.pdf,.json" onChange={(e) => setFile(e.target.files[0])} aria-label="Choose file" />
      </div>
      <div className="form-grid">
        <div className="field full"><label htmlFor="kb-title">Title</label><input id="kb-title" className="input" value={meta.title} onChange={(e) => setMeta({ ...meta, title: e.target.value })} placeholder="Defaults to the first heading" /></div>
        <div className="field"><label htmlFor="kb-type">Source type</label><select id="kb-type" className="select" value={meta.source_type} onChange={(e) => setMeta({ ...meta, source_type: e.target.value })}>{types.map((t) => <option key={t} value={t}>{t.replace('_', ' ')}</option>)}</select></div>
        <div className="field"><label htmlFor="kb-cat">Category</label><input id="kb-cat" className="input" value={meta.category} onChange={(e) => setMeta({ ...meta, category: e.target.value })} /></div>
        <div className="field full"><label htmlFor="kb-app">Application</label><input id="kb-app" className="input" value={meta.application} onChange={(e) => setMeta({ ...meta, application: e.target.value })} /></div>
      </div>
      {error && <ErrorNotice error={error} />}
      <button className="btn btn-primary" disabled={!file || busy}>{busy ? 'Uploading & indexing…' : 'Upload and index'}</button>
    </form>
  )
}

function DocDetail({ id, onClose, onDeleted }) {
  const { data: doc, error, loading } = useApi(() => api.knowledgeDoc(id), [id])
  const [tab, setTab] = useState('content')
  const remove = async () => {
    if (!window.confirm(`Delete ${id} from the knowledge base?`)) return
    try { await api.deleteKnowledge(id); toast(`Deleted ${id}`); onDeleted() } catch (e) { toast(e.message, 'error') }
  }
  return (
    <Drawer onClose={onClose} header={doc ? (
      <div className="stack" style={{ gap: 6 }}>
        <div className="row-wrap"><span className="tag tag-blue">{doc.id}</span><span className="tag">{doc.source_type.replace('_', ' ')}</span>
          {doc.is_synthetic && <span className="tag tag-synthetic">synthetic</span>}<span className="tag">{doc.chunk_count} chunks</span></div>
        <h2>{doc.title}</h2>
      </div>) : <h2>{id}</h2>}>
      {loading && <Loading />}
      <ErrorNotice error={error} />
      {doc && (
        <>
          <dl className="kv card card-pad">
            <dt>File</dt><dd className="mono">{doc.filename}</dd>
            <dt>Category</dt><dd>{doc.category}</dd>
            <dt>Application</dt><dd>{doc.application}</dd>
            <dt>Error codes</dt><dd>{doc.error_codes.join(', ') || '—'}</dd>
            <dt>Indexed</dt><dd>{fmtDate(doc.indexed_at)} {doc.error && <span className="subtle">({doc.error})</span>}</dd>
            <dt>Origin</dt><dd>{doc.origin}</dd>
          </dl>
          <div className="pill-tabs" role="tablist">
            {['content', 'chunks', 'related'].map((t) => <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'active' : ''} onClick={() => setTab(t)}>{t === 'related' ? `Related incidents (${doc.related_incident_records.length})` : t[0].toUpperCase() + t.slice(1)}</button>)}
          </div>
          {tab === 'content' && <div className="doc-content">{doc.content}</div>}
          {tab === 'chunks' && <div className="stack" style={{ gap: 8 }}>{doc.chunks.map((c) => (
            <div key={c.id}><div className="subtle">#{c.index} · {c.section} · {c.chars} chars</div><div className="chunk">{c.text}</div></div>
          ))}</div>}
          {tab === 'related' && (doc.related_incident_records.length === 0 ? <div className="subtle">No related incidents.</div> : (
            <table className="table"><thead><tr><th>ID</th><th>Title</th><th>Severity</th><th>Status</th></tr></thead>
              <tbody>{doc.related_incident_records.map((i) => (
                <tr key={i.id}><td><Link to={`/incidents/${i.id}`}>{i.id}</Link></td><td>{i.title}</td><td><SeverityBadge value={i.severity} /></td><td><StatusBadge value={i.status} /></td></tr>
              ))}</tbody></table>
          ))}
          {doc.origin === 'upload' && <button className="btn btn-danger" onClick={remove}><Trash2 size={14} /> Delete document</button>}
        </>
      )}
    </Drawer>
  )
}

export default function KnowledgeBase() {
  const [filter, setFilter] = useState({ q: '', source_type: '' })
  const docs = useApi(() => api.knowledge(filter), [JSON.stringify(filter)])
  const types = useApi(() => api.sourceTypes(), [])
  const settings = useApi(() => api.settings(), [])
  const [query, setQuery] = useState('')
  const [showAll, setShowAll] = useState(false)
  const [results, setResults] = useState(null)
  const [searching, setSearching] = useState(false)
  const [reindexing, setReindexing] = useState(false)
  const [selected, setSelected] = useState(null)
  const [searchError, setSearchError] = useState(null)

  const search = async (e) => {
    e?.preventDefault()
    if (query.trim().length < 2) return
    setSearching(true)
    setSearchError(null)
    try { setResults(await api.searchKnowledge({ query, include_below_threshold: showAll, top_k: 8 })) } catch (err) { setSearchError(err) } finally { setSearching(false) }
  }
  const reindex = async () => {
    setReindexing(true)
    try {
      const r = await api.reindex()
      toast(`Re-indexed ${r.documents} documents into ${r.chunks} chunks in ${r.duration_seconds}s · vectors ${r.vector_index}`)
      docs.reload(); settings.reload()
    } catch (e) { toast(e.message, 'error') } finally { setReindexing(false) }
  }
  const status = settings.data?.status
  const manifest = status?.vector_index?.manifest

  return (
    <div className="stack">
      <div className="page-header">
        <div><h1>Knowledge Base</h1><p>Runbooks, procedures, application guides and historical incidents used for retrieval-augmented generation.</p></div>
        <button className="btn btn-primary" onClick={reindex} disabled={reindexing}><RefreshCw size={15} className={reindexing ? 'spin' : ''} /> {reindexing ? 'Re-indexing…' : 'Re-index all'}</button>
      </div>
      {status && (
        <Notice kind={status.vector_index.usable ? 'info' : 'warn'}>
          {status.knowledge.documents} documents · {status.knowledge.chunks} chunks · retrieval mode <strong>{status.mode.retrieval}</strong>
          {manifest?.embedding_model && <> · embeddings <strong>{manifest.embedding_model}</strong> · chunk size {manifest.chunk_size} / overlap {manifest.chunk_overlap}</>}
          {!status.vector_index.usable && <> — {status.vector_index.detail}</>}
        </Notice>
      )}
      <div className="grid grid-3">
        <div className="span-2 stack">
          <form className="card card-pad stack" style={{ gap: 10 }} onSubmit={search}>
            <h2>Semantic search</h2>
            <div className="row">
              <div className="ask-box" style={{ boxShadow: 'none', maxWidth: 'none' }}><Search size={15} color="#8a94ab" />
                <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. ORA-12170 timeout after firewall change" aria-label="Search knowledge" /></div>
              <button className="btn btn-primary" disabled={searching}>{searching ? 'Searching…' : 'Search'}</button>
            </div>
            <label className="row subtle"><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Show results below the relevance threshold (for inspection)</label>
            {searchError && <ErrorNotice error={searchError} />}
            {results && (
              <div className="stack" style={{ gap: 8 }}>
                <div className="subtle">Mode: {results.mode} · threshold {results.threshold.toFixed(2)} · {results.filtered_out} chunk(s) filtered as irrelevant</div>
                {results.hits.length === 0 && <Notice>No document passed the relevance threshold, so nothing is returned rather than weak matches.</Notice>}
                {results.hits.map((h) => (
                  <div key={h.chunk_id} className="extra-card" style={{ opacity: h.above_threshold ? 1 : 0.55 }}>
                    <div className="row-wrap">
                      <button className="tag tag-blue" style={{ border: 0, cursor: 'pointer' }} onClick={() => setSelected(h.doc_id)}>{h.doc_id}</button>
                      <strong>{h.title}</strong><span className="subtle">{h.section}</span><span className="spacer" />
                      <span className="tabular subtle">score {h.score.toFixed(2)} (dense {h.dense_score?.toFixed(2) ?? '—'}, keyword {h.lexical_score?.toFixed(2)})</span>
                      {!h.above_threshold && <span className="tag">below threshold</span>}
                    </div>
                    <div className="chunk" style={{ marginTop: 6, border: 0, padding: 0 }}>{h.text.split('\n').slice(1).join('\n').slice(0, 500)}</div>
                  </div>
                ))}
              </div>
            )}
          </form>
          <div className="card">
            <div className="card-header">
              <h2>Documents</h2>
              <div className="filters">
                <input className="input" placeholder="Filter by title or ID" value={filter.q} onChange={(e) => setFilter({ ...filter, q: e.target.value })} aria-label="Filter documents" />
                <select className="select" value={filter.source_type} onChange={(e) => setFilter({ ...filter, source_type: e.target.value })} aria-label="Source type">
                  <option value="">All types</option>{types.data?.map((t) => <option key={t} value={t}>{t.replace('_', ' ')}</option>)}</select>
              </div>
            </div>
            <div className="card-body table-wrap">
              <ErrorNotice error={docs.error} />
              {docs.loading && !docs.data && <Loading />}
              {docs.data && (
                <table className="table">
                  <thead><tr><th>ID</th><th>Title</th><th>Type</th><th>Application</th><th>Chunks</th><th>Status</th></tr></thead>
                  <tbody>{docs.data.map((d) => (
                    <tr key={d.id} className="clickable" onClick={() => setSelected(d.id)}>
                      <td className="mono nowrap">{d.id}</td><td className="title-cell">{d.title}</td><td>{d.source_type.replace('_', ' ')}</td>
                      <td>{d.application}</td><td className="tabular">{d.chunk_count}</td>
                      <td><span className={`badge ${d.status === 'indexed' ? 'ap-approved' : 'ap-rejected'}`}>{d.status}</span>{d.error && <span className="subtle" title={d.error}> · lexical</span>}</td>
                    </tr>
                  ))}</tbody>
                </table>
              )}
            </div>
          </div>
        </div>
        <div className="stack">
          <UploadPanel types={types.data || ['runbook']} onUploaded={() => { docs.reload(); settings.reload() }} />
          <div className="card card-pad stack" style={{ gap: 6 }}>
            <h2>How retrieval works</h2>
            <p className="subtle" style={{ margin: 0 }}>Documents are split on headings, then into ~{manifest?.chunk_size || 1000}-character chunks with overlap, each prefixed with its title and section.
              Queries combine dense similarity (Ollama embeddings in ChromaDB) with BM25 keyword matching so exact error codes count.
              Chunks below the relevance threshold are discarded. See docs/rag_design.md.</p>
          </div>
        </div>
      </div>
      {selected && <DocDetail id={selected} onClose={() => setSelected(null)} onDeleted={() => { setSelected(null); docs.reload() }} />}
    </div>
  )
}
