import { lazy, StrictMode, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import AccountGate from './AccountGate.jsx'
import ErrorBoundary from './ErrorBoundary.jsx'
import GlobalWindowBar from './components/WindowControls.jsx'

export const App = lazy(() => import('./App.jsx'))

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <GlobalWindowBar />
    <ErrorBoundary level="app">
      <AccountGate>
        <Suspense fallback={location.search.includes('mode=') ? null : <div className="na-loading" role="status">Starting Nova…</div>}>
          <App />
        </Suspense>
      </AccountGate>
    </ErrorBoundary>
  </StrictMode>,
)
