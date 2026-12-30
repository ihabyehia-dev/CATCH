import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import {
  AlertCircle, ArrowRight, CheckCircle2, ChevronDown, CircleDot, Clock3,
  FileArchive, FileCode2, FlaskConical, LoaderCircle, Play, RefreshCw,
  ShieldCheck, Sparkles, UploadCloud, XCircle,
} from 'lucide-react'

type Project = { project_id: string; name: string; file_count?: number }
type TestCase = { nodeid: string; outcome: string; message?: string; duration_seconds?: number }
type Detection = { framework: string; language: string; evidence: string; runnable: boolean }
type Report = {
  framework?: string
  language?: string
  report_complete?: boolean
  error?: string
  counts?: Record<string, number>
  tests?: TestCase[]
  execution?: { outcome?: string; exit_code?: number | null; duration_seconds?: number; backend?: string; stdout?: string; stderr?: string; output_truncated?: boolean }
}
type Job = { job_id: string; project_id: string; kind?: string; status: string; error?: string; report?: Report | null; duration_seconds?: number | null }
type Props = {
  active: boolean
  projects: Project[]
  selectedId: string
  busy: boolean
  onSelectProject: (id: string) => void
  onUploadZip: (file: File) => void
  onExplain: (framework: string, test: TestCase, projectId: string) => void
  onExplainAll: (info: { framework: string; language: string; projectId: string; jobId: string; counts: Record<string, number>; tests: TestCase[]; error?: string; stderr?: string; truncated?: boolean }) => void
  onResetSession: (jobMayContinue: boolean) => void
  aiBusy: boolean
}
const LANGUAGES = [
  { value: '', label: 'Automatically detected' },
  { value: 'python', label: 'Python' },
  { value: 'javascript', label: 'JavaScript' },
  { value: 'typescript', label: 'TypeScript' },
  { value: 'java', label: 'Java' },
  { value: 'go', label: 'Go' },
  { value: 'rust', label: 'Rust' },
]
const KNOWN = new Set(['pytest', 'vitest', 'jest', 'go', 'maven', 'cargo'])
const RUNNABLE = new Set(['pytest', 'vitest', 'jest', 'go'])
const labelOf = (framework: string) => ({ pytest: 'pytest', vitest: 'Vitest', jest: 'Jest', go: 'Go test', maven: 'Maven / JUnit', cargo: 'Cargo test' } as Record<string, string>)[framework] ?? framework
const languageMatches = (detected: Detection, language: string) =>
  !language || detected.language === language || (detected.language === 'javascript/typescript' && ['javascript', 'typescript'].includes(language))
const isRunning = (status: string | undefined) => status === 'running' || status === 'queued'

async function getJSON<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response
  try { response = await fetch(path, { cache: 'no-store', ...options }) }
  catch { throw new Error('Cannot connect to the CATCH backend on port 8765.') }
  const body = await response.text()
  let parsed: unknown = null
  try { parsed = body ? JSON.parse(body) : null } catch { throw new Error(`Invalid response from the backend (HTTP ${response.status}).`) }
  if (!response.ok) {
    const detail = parsed && typeof parsed === 'object' && 'detail' in parsed && typeof parsed.detail === 'string' ? parsed.detail : `Request failed (HTTP ${response.status}).`
    throw new Error(detail)
  }
  return parsed as T
}

export default function FrameworkWorkspace({ active, projects, selectedId, busy, onSelectProject, onUploadZip, onExplain, onExplainAll, onResetSession, aiBusy }: Props) {
  const fileInput = useRef<HTMLInputElement>(null)
  const [detected, setDetected] = useState<Detection[]>([])
  const [language, setLanguage] = useState('')
  const [framework, setFramework] = useState('')
  const [job, setJob] = useState<Job | null>(null)
  const [loading, setLoading] = useState(false)
  const [starting, setStarting] = useState(false)
  const [refreshVersion] = useState(0)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')
  const requestEpoch = useRef(0)

  // Project changes and session resets invalidate stale requests. Never hydrate a new
  // session from project history: historical runs remain on the server, not in this UI.
  useEffect(() => {
    requestEpoch.current++
    setFramework(''); setLanguage(''); setDetected([]); setJob(null); setError('')
  }, [selectedId])

  useEffect(() => {
    if (!active || !selectedId) return
    const controller = new AbortController()
    const epoch = requestEpoch.current
    setLoading(true)
    void getJSON<{ frameworks?: Detection[]; note?: string }>(
      `/api/projects/${encodeURIComponent(selectedId)}/frameworks`, { signal: controller.signal }
    ).then(data => {
      if (controller.signal.aborted || requestEpoch.current !== epoch) return
      const list = Array.isArray(data.frameworks)
        ? data.frameworks.filter(item => item && KNOWN.has(item.framework) && typeof item.language === 'string') : []
      setDetected(list)
      setFramework(current => list.some(item => item.framework === current) ? current : list.length === 1 ? list[0].framework : '')
    }).catch(cause => {
      if (!controller.signal.aborted && requestEpoch.current === epoch) setError(cause instanceof Error ? cause.message : 'Framework detection failed.')
    }).finally(() => {
      if (!controller.signal.aborted && requestEpoch.current === epoch) setLoading(false)
    })
    return () => controller.abort()
  }, [active, selectedId, refreshVersion])

  useEffect(() => {
    if (!active || !job || !isRunning(job.status) || job.project_id !== selectedId) return
    const controller = new AbortController()
    const epoch = requestEpoch.current
    const timer = window.setTimeout(() => {
      void getJSON<Job>(`/api/jobs/${encodeURIComponent(job.job_id)}`, { signal: controller.signal })
        .then(latest => {
          if (!controller.signal.aborted && requestEpoch.current === epoch && latest.project_id === selectedId && latest.job_id === job.job_id) {
            setJob(latest); setError('')
          }
        }).catch(cause => {
          if (!controller.signal.aborted && requestEpoch.current === epoch) setError(cause instanceof Error ? cause.message : 'Could not fetch job status.')
        })
    }, 2000)
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [active, job, selectedId])

  const options = detected.filter(item => languageMatches(item, language))
  const chosen = options.find(item => item.framework === framework)
  const report = job?.report
  const testCases = Array.isArray(report?.tests) ? report.tests : []
  const counts = report?.counts ?? {}
  const passes = counts.passed ?? 0
  const failures = (counts.failed ?? 0) + (counts.error ?? 0)
  const skips = (counts.skipped ?? 0) + (counts.xfail ?? 0)
  const complete = report?.report_complete === true
  const running = isRunning(job?.status)
  const project = projects.find(item => item.project_id === selectedId)

  async function startRun() {
    if (!selectedId || !chosen?.runnable || !RUNNABLE.has(chosen.framework) || busy || starting || running) return
    const epoch = requestEpoch.current
    setStarting(true); setError(''); setJob(null)
    try {
      const queued = await getJSON<{ job_id: string; status: string; kind: string }>(`/api/projects/${encodeURIComponent(selectedId)}/run-framework`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ framework: chosen.framework }),
      })
      if (!queued.job_id) throw new Error('Backend did not return a job ID.')
      if (requestEpoch.current !== epoch) return
      setJob({ project_id: selectedId, job_id: queued.job_id, kind: queued.kind, status: queued.status })
    } catch (cause) { if (requestEpoch.current === epoch) setError(cause instanceof Error ? cause.message : 'Could not start the test job.') }
    finally { if (requestEpoch.current === epoch) setStarting(false) }
  }

  async function refreshStatus() {
    if (!job || refreshing || starting) return
    const epoch = requestEpoch.current
    setRefreshing(true)
    try {
      const latest = await getJSON<Job>(`/api/jobs/${encodeURIComponent(job.job_id)}`)
      if (requestEpoch.current === epoch && latest.project_id === selectedId && latest.job_id === job.job_id) {
        setJob(latest); setError('')
      }
    } catch (cause) {
      if (requestEpoch.current === epoch) setError(cause instanceof Error ? cause.message : 'Could not refresh this job.')
    } finally { if (requestEpoch.current === epoch) setRefreshing(false) }
  }

  function newTestSession() {
    const mayContinue = running || starting
    if (mayContinue && !window.confirm('A test job may keep running on the backend. Start a fresh workspace without cancelling that job?')) return
    requestEpoch.current++
    if (fileInput.current) fileInput.current.value = ''
    setDetected([]); setLanguage(''); setFramework(''); setJob(null); setError('')
    setLoading(false); setStarting(false); setRefreshing(false)
    onResetSession(mayContinue)
  }

  function chooseUpload(event: ChangeEvent<HTMLInputElement>) {
    const picked = event.target.files?.[0]
    event.target.value = ''
    if (!picked) return
    if (!picked.name.toLowerCase().endsWith('.zip')) { setError('Please select a ZIP project archive.'); return }
    if (picked.size > 25 * 1024 * 1024) { setError('The ZIP exceeds the 25 MB upload limit.'); return }
    onUploadZip(picked)
  }

  return <section className="framework-workspace" aria-labelledby="framework-heading">
    <div className="framework-heading"><div><span className="framework-eyebrow"><FlaskConical size={16}/> CATCH TEST ENGINE</span><h1 id="framework-heading">Test your code, any supported language.</h1><p>Select a project, detect its available framework and execute real tests inside CATCH's approved environment.</p></div><span className="framework-docker"><ShieldCheck size={16}/> Docker isolated</span></div>
    <div className="framework-session-actions" aria-label="Testing session controls">
      <button type="button" className="framework-new-session" disabled={busy && !running} onClick={newTestSession} title="Clear only the active UI session; saved projects and test history are kept"><RefreshCw size={16}/> New Test Session</button>
      <span>Start fresh without deleting your projects or historical results.</span>
    </div>
    <div className="framework-grid">
      <div className="framework-panel">
        <div className="framework-section-heading"><span className="framework-section-number">01</span><div><h2>Your project</h2><p>Select an uploaded project or import a ZIP.</p></div></div>
        <label className="framework-label" htmlFor="framework-project">Project</label>
        <select id="framework-project" value={selectedId} disabled={busy || starting || running} onChange={e => onSelectProject(e.target.value)}>
          <option value="">Choose a project...</option>
          {projects.map(item => <option key={item.project_id} value={item.project_id}>{item.name} · {item.file_count ?? 0} files</option>)}
        </select>
        <div className="framework-upload">
          <input type="file" ref={fileInput} accept=".zip,application/zip" className="screen-reader" aria-label="Upload a project ZIP" onChange={chooseUpload}/>
          <button type="button" className="framework-upload-btn" disabled={busy || running || starting} onClick={() => fileInput.current?.click()}><UploadCloud size={17}/> Upload ZIP project</button>
          <span>25 MB maximum · No automatic dependency installation</span>
        </div>
        {project && <p className="framework-project-selected"><FileArchive size={15}/> {project.name}</p>}
      </div>
      <div className="framework-panel">
        <div className="framework-section-heading"><span className="framework-section-number">02</span><div><h2>Language & framework</h2><p>Read from project metadata. Detection never runs code.</p></div></div>
        <label className="framework-label" htmlFor="framework-language">Language</label>
        <select id="framework-language" disabled={!selectedId || loading} value={language} onChange={e => { setLanguage(e.target.value); setFramework('') }}>
          {LANGUAGES.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select>
        <label className="framework-label" htmlFor="framework-choice">Testing framework</label>
        <select id="framework-choice" disabled={!selectedId || loading || !options.length} value={framework} onChange={e => setFramework(e.target.value)}>
          <option value="">{loading ? 'Detecting frameworks...' : options.length ? 'Select a detected framework' : 'No framework detected'}</option>
          {options.map(item => <option key={item.framework} value={item.framework}>{labelOf(item.framework)}{!item.runnable ? ' · not enabled' : ''}</option>)}
        </select>
        {chosen ? <div className="framework-detection"><CircleDot size={15}/><div><strong>{chosen.evidence}</strong><span>{chosen.runnable ? 'Adapter available — execution still requires a prepared Docker image and dependencies.' : 'Detection only. Execution is not implemented in this release.'}</span></div></div> : selectedId && !loading && <p className="framework-muted">{options.length > 1 ? 'This project declares multiple frameworks. Choose one before running tests.' : 'Select a framework. Java / Rust execution is not enabled in Phase 1.'}</p>}
      </div>
    </div>
    <div className="framework-runbar">
      <div><strong>Execution environment</strong><p>Approved Docker image · no network · 120s timeout · 1 CPU · 2 GiB RAM · 64 processes.</p></div>
      <button type="button" className="framework-run" disabled={!selectedId || !chosen?.runnable || !RUNNABLE.has(chosen.framework) || busy || starting || running} onClick={() => void startRun()}>{starting || running ? <LoaderCircle size={17} className="spin"/> : <Play size={17}/>} {starting ? 'Starting...' : running ? 'Tests running...' : 'Run tests'} <ArrowRight size={16}/></button>
    </div>
    <div className="framework-status" aria-live="polite">
      {error && <div className="framework-error" role="alert"><AlertCircle size={17}/> {error}</div>}
      <div className="framework-result-header"><div><h2>Test results</h2><p>Results appear only after the backend has executed a real job.</p></div><button type="button" className="framework-refresh" disabled={!job || refreshing || starting} onClick={() => void refreshStatus()}><RefreshCw size={15} className={refreshing ? "spin" : ""}/> {refreshing ? "Refreshing..." : "Refresh Status"}</button></div>
      {!job ? <div className="framework-empty"><FlaskConical size={27}/><p>No test run selected yet.</p><span>Choose a detected, runnable framework to begin.</span></div> : <>
        <div className="framework-job-line"><strong><span className={`framework-dot ${running ? 'working' : complete && failures === 0 ? 'good' : 'bad'}`}/>{running ? 'Execution in progress' : complete ? failures ? 'Tests completed with failures' : 'Tests completed' : job.status === 'error' ? 'Execution incomplete' : job.status}</strong><span>{labelOf(job.kind || report?.framework || '')} · {job.job_id.slice(0, 8)} · {report?.execution?.backend || 'Docker'}</span></div>
        <div className="framework-metrics"><div><CheckCircle2 size={16}/><strong>{complete ? passes : '—'}</strong><span>Passed</span></div><div><XCircle size={16}/><strong>{complete ? failures : '—'}</strong><span>Failed</span></div><div><CircleDot size={16}/><strong>{complete ? skips : '—'}</strong><span>Skipped</span></div><div><Clock3 size={16}/><strong>{typeof report?.execution?.duration_seconds === 'number' ? `${report.execution.duration_seconds.toFixed(1)}s` : '—'}</strong><span>Duration</span></div></div>
        {(job.error || report?.error) && <div className="framework-error"><AlertCircle size={17}/>{String(job.error || report?.error).slice(0, 4000)}</div>}
        {!running && (failures > 0 || testCases.some(item => ['failed', 'error'].includes(item.outcome)) || job.error || report?.error) &&
          <div className="framework-ai-summary"><div><strong>Need help fixing this run?</strong><p>Review all available failure evidence with GPT-OSS. No files will be changed automatically.</p></div>
            <button type="button" className="framework-explain-all" disabled={aiBusy} onClick={() => onExplainAll({
              framework: job.kind || report?.framework || framework, language: report?.language || chosen?.language || language,
              projectId: selectedId, jobId: job.job_id, counts,
              tests: testCases, error: job.error || report?.error,
              stderr: report?.execution?.stderr, truncated: report?.execution?.output_truncated,
            })}><Sparkles size={16}/> Explain All Errors &amp; Suggest Fixes</button></div>}
        {testCases.length > 0 && <div className="framework-test-list"><h3>Individual tests <span>Showing {Math.min(testCases.length, 100)} of {testCases.length}</span></h3>{testCases.slice(0, 100).map((test, index) => <div className="framework-test-case" key={`${test.nodeid}-${index}`}><span className={`framework-test-outcome ${test.outcome}`}><FileCode2 size={15}/>{test.outcome}</span><div><strong>{test.nodeid}</strong>{test.message && <pre>{test.message.slice(0, 2400)}</pre>}</div>{['failed', 'error'].includes(test.outcome) && <button type="button" className="framework-explain" onClick={() => onExplain(job.kind || report?.framework || '', test, selectedId)}><Sparkles size={15}/> Explain with AI</button>}</div>)}</div>}
        {report?.execution && <details className="framework-logs"><summary>Captured execution logs <ChevronDown size={15}/></summary><pre>{`STDOUT\n${(report.execution.stdout || '').slice(0, 4000)}\n\nSTDERR\n${(report.execution.stderr || '').slice(0, 4000)}`}</pre>{report.execution.output_truncated && <p>Output was truncated by the execution limit.</p>}</details>}
        {job.report && <a className="framework-download" href={`/api/jobs/${encodeURIComponent(job.job_id)}/report`} download={`catch-${job.kind || 'tests'}.json`}>Download machine-readable report</a>}
      </>}
    </div>
  </section>
}
