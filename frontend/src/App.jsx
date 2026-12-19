import { Suspense, lazy } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import { Loading } from './components/ui'

// Route-level code splitting keeps the initial bundle small.
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Chat = lazy(() => import('./pages/Chat'))
const Incidents = lazy(() => import('./pages/Incidents'))
const Investigations = lazy(() => import('./pages/Investigations'))
const KnowledgeBase = lazy(() => import('./pages/KnowledgeBase'))
const Approvals = lazy(() => import('./pages/Approvals'))
const Analytics = lazy(() => import('./pages/Analytics'))
const Settings = lazy(() => import('./pages/Settings'))

const page = (C) => <Suspense fallback={<Loading />}><C /></Suspense>

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={page(Dashboard)} />
          <Route path="chat" element={page(Chat)} />
          <Route path="chat/:conversationId" element={page(Chat)} />
          <Route path="incidents" element={page(Incidents)} />
          <Route path="incidents/:incidentId" element={page(Incidents)} />
          <Route path="investigations" element={page(Investigations)} />
          <Route path="investigations/:investigationId" element={page(Investigations)} />
          <Route path="knowledge" element={page(KnowledgeBase)} />
          <Route path="approvals" element={page(Approvals)} />
          <Route path="analytics" element={page(Analytics)} />
          <Route path="settings" element={page(Settings)} />
          <Route path="*" element={<div className="empty">Page not found.</div>} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
