import { useState } from 'react'
import { api } from '../services/api'
import { useApi } from '../hooks/useApi'
import { ChartCard, GroupedBarChart, HBarList, SEVERITY_COLORS, SimpleBarChart, StackedSeverityChart, TrendLine } from '../components/charts'
import { ErrorNotice, Loading, Notice, fmtHours, fmtPct } from '../components/ui'

function Stat({ label, value, sub, title }) {
  return <div className="card kpi" title={title}><div className="kpi-label">{label}</div><div className="kpi-value">{value}</div>{sub && <div className="kpi-sub">{sub}</div>}</div>
}

function EvaluationReport() {
  const { data, error, loading } = useApi(() => api.evaluation(), [])
  if (loading) return <Loading />
  if (error) return <Notice kind="warn">{error.message}</Notice>
  const r = data.retrieval
  return (
    <div className="stack">
      <Notice>Measured on {data.dataset.retrieval_queries} synthetic queries ({data.generated_at}, LLM {data.config.llm_model}, embeddings {data.config.embedding_model}). Small synthetic set: treat as a sanity check, not a benchmark.</Notice>
      <div className="grid grid-kpi">
        <Stat label={`Precision@${r.k}`} value={fmtPct(r.hybrid.precision_at_k, 1)} sub="hybrid retrieval" />
        <Stat label={`Recall@${r.k}`} value={fmtPct(r.hybrid.recall_at_k, 1)} sub="hybrid retrieval" />
        <Stat label="MRR" value={r.hybrid.mrr.toFixed(3)} sub="primary document rank" />
        <Stat label="Negative queries rejected" value={`${r.negatives.rejected}/${r.negatives.total}`} sub="no result above threshold" />
        <Stat label="Root-cause accuracy" value={data.agent ? fmtPct(data.agent.root_cause_accuracy, 0) : '—'} sub={data.agent ? `${data.agent.cases} LLM runs` : 'not run'} />
        <Stat label="Citation correctness" value={data.agent ? fmtPct(data.agent.citation_correctness, 0) : '—'} sub={data.agent ? `after grounding check · ${data.agent.invented_citations_removed_per_case} invented/case removed` : 'cited docs that were retrieved'} />
      </div>
      <ChartCard title="Retrieval strategy comparison" subtitle={`Same queries, k = ${r.k}`} rows={r.comparison}
        columns={[{ key: 'mode', label: 'Mode' }, { key: 'precision_at_k', label: 'Precision@k', format: (v) => fmtPct(v, 1) },
          { key: 'recall_at_k', label: 'Recall@k', format: (v) => fmtPct(v, 1) }, { key: 'mrr', label: 'MRR', format: (v) => v.toFixed(3) },
          { key: 'negatives_rejected', label: 'Negatives rejected' }]}>
        <GroupedBarChart data={r.comparison.map((c) => ({ mode: c.mode, Precision: +(c.precision_at_k * 100).toFixed(1), Recall: +(c.recall_at_k * 100).toFixed(1) }))}
          xKey="mode" series={[{ key: 'Precision', label: 'Precision@k (%)' }, { key: 'Recall', label: 'Recall@k (%)' }]} />
      </ChartCard>
      {data.agent && (
        <div className="card card-pad stack" style={{ gap: 8 }}>
          <h2>Agent quality (LLM end-to-end)</h2>
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Metric</th><th>Value</th><th>Definition</th></tr></thead>
            <tbody>{Object.entries(data.agent.definitions).map(([k, d]) => (
              <tr key={k}><td>{k.replace(/_/g, ' ')}</td><td className="tabular">{typeof data.agent[k] !== 'number' ? '—' : k.endsWith('_per_case') ? data.agent[k].toFixed(2) : fmtPct(data.agent[k], 0)}</td><td className="subtle">{d}</td></tr>
            ))}</tbody>
          </table></div>
          {data.agent.calibration && (
            <><h3>Confidence calibration check</h3>
              <table className="table"><thead><tr><th>Confidence level</th><th>Cases</th><th>Root cause correct</th></tr></thead>
                <tbody>{[...data.agent.calibration].sort((a, b) => ['High', 'Medium', 'Low'].indexOf(a.level) - ['High', 'Medium', 'Low'].indexOf(b.level)).map((c) => <tr key={c.level}><td>{c.level}</td><td>{c.cases}</td><td>{fmtPct(c.accuracy, 0)}</td></tr>)}</tbody></table></>
          )}
        </div>
      )}
      {data.examples?.length > 0 && (
        <div className="card card-pad stack" style={{ gap: 8 }}>
          <h2>Failure analysis & hallucination tests</h2>
          {data.examples.map((e, i) => (
            <div key={i} className="extra-card"><div className="row-wrap"><span className="tag">{e.id}</span><strong>{e.kind}</strong>
              <span className={`badge ${e.passed ? 'ap-approved' : 'ap-rejected'}`}>{e.passed ? 'pass' : 'fail'}</span></div>
              <div className="subtle" style={{ marginTop: 4 }}>{e.query}</div><div style={{ marginTop: 4 }}>{e.observation}</div></div>
          ))}
        </div>
      )}
    </div>
  )
}

export default function Analytics() {
  const [tab, setTab] = useState(() => (new URLSearchParams(window.location.search).get('tab') === 'eval' ? 'eval' : 'incidents'))
  const { data, error, loading, reload } = useApi(() => api.analytics(), [])
  return (
    <div className="stack">
      <div className="page-header">
        <div><h1>Analytics</h1><p>Incident metrics and AI quality computed from application data.</p></div>
        <div className="pill-tabs" role="tablist">
          <button role="tab" aria-selected={tab === 'incidents'} className={tab === 'incidents' ? 'active' : ''} onClick={() => setTab('incidents')}>Incident analytics</button>
          <button role="tab" aria-selected={tab === 'eval'} className={tab === 'eval' ? 'active' : ''} onClick={() => setTab('eval')}>RAG evaluation</button>
        </div>
      </div>
      {tab === 'eval' ? <EvaluationReport /> : (
        <>
          <ErrorNotice error={error} onRetry={reload} />
          {loading && !data && <Loading />}
          {data && (
            <>
              <div className="grid grid-kpi">
                <Stat label="Incidents" value={data.totals.incidents} sub={`${data.totals.resolved} resolved`} />
                <Stat label="Avg resolution time" value={fmtHours(data.avg_resolution_hours)} sub="resolved incidents" />
                <Stat label="Resolution success rate" value={fmtPct(data.resolution_success_rate)} title={data.definitions.resolution_success_rate} sub="never reopened" />
                <Stat label="Reopening rate" value={fmtPct(data.reopening_rate)} title={data.definitions.reopening_rate} sub="of resolved incidents" />
                <Stat label="AI acceptance rate" value={fmtPct(data.ai_acceptance_rate)} title={data.definitions.ai_acceptance_rate}
                  sub={`${data.ai_acceptance_detail.approved} approved · ${data.ai_acceptance_detail.rejected} rejected`} />
                <Stat label="AI investigations" value={data.totals.investigations} sub={data.investigations.avg_confidence !== null ? `avg confidence ${fmtPct(data.investigations.avg_confidence)}` : 'none yet'} />
              </div>
              <div className="grid grid-3">
                <div className="span-2">
                  <ChartCard title="Incident volume over time" subtitle="Incidents created per week, by severity" rows={data.volume_over_time}
                    columns={[{ key: 'week', label: 'Week of' }, { key: 'total', label: 'Total' }, ...['Critical', 'High', 'Medium', 'Low'].map((s) => ({ key: s, label: s }))]}>
                    <StackedSeverityChart data={data.volume_over_time} />
                  </ChartCard>
                </div>
                <ChartCard title="Incidents by severity" rows={data.by_severity} columns={[{ key: 'severity', label: 'Severity' }, { key: 'count', label: 'Incidents' }]}>
                  <SimpleBarChart data={data.by_severity} xKey="severity" yKey="count" name="Incidents" colorFor={(d) => SEVERITY_COLORS[d.severity]} />
                </ChartCard>
              </div>
              <div className="grid grid-3">
                <ChartCard title="Top recurring issues" subtitle="Incidents per category" rows={data.top_recurring_issues}
                  columns={[{ key: 'category', label: 'Category' }, { key: 'count', label: 'Incidents' }]}>
                  <HBarList data={data.top_recurring_issues} labelKey="category" valueKey="count" />
                </ChartCard>
                <ChartCard title="Root cause distribution" subtitle="Incidents with a recorded root cause" rows={data.root_cause_distribution}
                  columns={[{ key: 'root_cause', label: 'Root cause' }, { key: 'count', label: 'Incidents' }]}>
                  <HBarList data={data.root_cause_distribution} labelKey="root_cause" valueKey="count" />
                </ChartCard>
                <ChartCard title="Most frequent error codes" rows={data.top_error_codes} columns={[{ key: 'error_code', label: 'Error code' }, { key: 'count', label: 'Incidents' }]}>
                  <HBarList data={data.top_error_codes} labelKey="error_code" valueKey="count" />
                </ChartCard>
              </div>
              <div className="grid grid-3">
                <ChartCard title="Average resolution time by severity" subtitle="Hours from creation to resolution" rows={data.avg_resolution_by_severity}
                  columns={[{ key: 'severity', label: 'Severity' }, { key: 'hours', label: 'Avg hours' }, { key: 'count', label: 'Resolved' }]}>
                  <SimpleBarChart data={data.avg_resolution_by_severity} xKey="severity" yKey="hours" name="Avg hours" format={(v) => `${Number(v).toFixed(1)}h`}
                    colorFor={(d) => SEVERITY_COLORS[d.severity]} />
                </ChartCard>
                <ChartCard title="Resolution time trend" subtitle="Monthly average (hours)" rows={data.resolution_time_trend}
                  columns={[{ key: 'month', label: 'Month' }, { key: 'hours', label: 'Avg hours' }, { key: 'count', label: 'Resolved' }]}>
                  <TrendLine data={data.resolution_time_trend} xKey="month" yKey="hours" name="Avg hours" format={(v) => `${Number(v).toFixed(1)}h`} />
                </ChartCard>
                <ChartCard title="AI recommendation decisions by risk" subtitle="Approved vs rejected remediation actions" rows={data.ai_acceptance_detail.by_risk.filter((r) => r.approved + r.rejected > 0)}
                  columns={[{ key: 'risk', label: 'Risk' }, { key: 'approved', label: 'Approved' }, { key: 'rejected', label: 'Rejected' }]}
                  empty="No approval decisions yet. Approve or reject an AI recommendation to see acceptance data.">
                  <GroupedBarChart data={data.ai_acceptance_detail.by_risk} xKey="risk" series={[{ key: 'approved', label: 'Approved' }, { key: 'rejected', label: 'Rejected' }]} />
                </ChartCard>
              </div>
              <p className="subtle">Definitions — {Object.entries(data.definitions).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${v}`).join(' · ')}</p>
            </>
          )}
        </>
      )}
    </div>
  )
}
