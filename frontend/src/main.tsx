import { StrictMode, Component, useEffect, type ErrorInfo, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

type BoundaryState = { error: Error | null; details: string }

function showStartupFailure(title: string, details: string) {
  const root = document.getElementById('root')
  if (!root || root.dataset.catchMounted === 'true') return
  root.innerHTML = ''
  const panel = document.createElement('div')
  panel.style.cssText = 'max-width:850px;margin:9vh auto;padding:28px;background:#171717;border:1px solid #a94b59;border-radius:14px;color:#f1f5f9;font:14px/1.6 system-ui,sans-serif;white-space:pre-wrap;overflow-wrap:anywhere'
  const heading = document.createElement('h2')
  heading.textContent = title
  heading.style.cssText = 'margin:0 0 12px;color:#ffb4bd'
  const message = document.createElement('pre')
  message.textContent = details
  message.style.cssText = 'white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.6 ui-monospace,monospace'
  panel.append(heading, message)
  root.append(panel)
}

class CatchErrorBoundary extends Component<{ children: ReactNode }, BoundaryState> {
  state: BoundaryState = { error: null, details: '' }

  static getDerivedStateFromError(error: Error): BoundaryState {
    return { error, details: error.stack || error.message }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('CATCH React render failure:', error, info.componentStack)
    this.setState({ details: `${error.stack || error.message}\n\nComponent stack:\n${info.componentStack || 'Unavailable'}` })
  }

  render() {
    if (this.state.error) {
      return (
        <main style={{ maxWidth: 850, margin: '9vh auto', padding: 28, borderRadius: 14, border: '1px solid #a94b59', background: '#171717', color: '#f1f5f9', fontFamily: 'system-ui, sans-serif' }}>
          <h1 style={{ color: '#ffb4bd' }}>CATCH frontend error</h1>
          <p>The dashboard failed to render. Copy the diagnostic below so we can fix the exact problem.</p>
          <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', fontSize: 12 }}>{this.state.details}</pre>
          <button type="button" onClick={() => window.location.reload()}>Retry dashboard</button>
        </main>
      )
    }
    return this.props.children
  }
}

window.addEventListener('error', event => {
  const details = event.error?.stack || event.message || 'Unknown JavaScript error'
  console.error('CATCH startup error:', details)
  showStartupFailure('CATCH startup error', details)
})

window.addEventListener('unhandledrejection', event => {
  const reason = event.reason
  console.error('CATCH unhandled promise rejection:', reason)
  showStartupFailure('CATCH startup error', reason?.stack || String(reason))
})

function MountedApp() {
  useEffect(() => { document.getElementById('root')?.setAttribute('data-catch-mounted', 'true') }, [])
  return <App />
}

const rootElement = document.getElementById('root')
if (!rootElement) {
  throw new Error('Missing #root element in index.html')
}

createRoot(rootElement).render(
  <StrictMode>
    <CatchErrorBoundary>
      <MountedApp />
    </CatchErrorBoundary>
  </StrictMode>,
)
