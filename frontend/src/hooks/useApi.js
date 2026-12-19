import { useCallback, useEffect, useRef, useState } from 'react'

/** Load data from an async function; re-runs when deps change. Returns { data, error, loading, reload }. */
export function useApi(fn, deps = [], { interval } = {}) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const fnRef = useRef(fn)
  fnRef.current = fn

  const load = useCallback(async (silent = false) => {
    if (!silent) setState((s) => ({ ...s, loading: true }))
    try {
      const data = await fnRef.current()
      setState({ data, error: null, loading: false })
    } catch (error) {
      setState((s) => ({ ...s, error, loading: false }))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)

  useEffect(() => {
    load()
    if (!interval) return undefined
    const t = setInterval(() => load(true), interval)
    return () => clearInterval(t)
  }, [load, interval])

  return { ...state, reload: load }
}

const APPROVER_KEY = 'incident-agent.approver'

/** Demo identity for approvals (no authentication in the demo; see docs/security.md). */
export function useApprover() {
  const [name, setName] = useState(() => localStorage.getItem(APPROVER_KEY) || 'demo.approver')
  const save = (v) => {
    setName(v)
    localStorage.setItem(APPROVER_KEY, v)
  }
  return [name, save]
}
