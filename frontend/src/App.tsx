import { useCallback, useEffect, useRef, useState, type ChangeEvent, type ReactNode } from 'react'
import {
  Activity, AlertCircle, ArrowRight, Check, CheckCircle2, ChevronDown, Clock3, Copy,
  Download, FileCode2, FolderOpen, Gauge, Info, LoaderCircle,
  Play, Plus, RefreshCw, ShieldCheck, Sparkles, Square,
  Trash2, UploadCloud, XCircle,
} from 'lucide-react'
import './App.css'

type Project = { project_id: string; name: string; created_at?: number; file_count?: number; diagnostic_count?: number; source_sha256?: string }
type Diagnostic = { severity?: string; level?: string; message?: string; description?: string; code?: string; rule?: string; path?: string; file?: string; line?: number }
type Analysis = { files?: unknown[]; diagnostics?: Diagnostic[]; skipped_paths?: unknown[]; statistics?: Record<string, unknown> }
type FileEntry = { path: string; size_bytes: number }
type TestCase = { nodeid: string; outcome: string; message?: string; duration_seconds?: number }
type DebugContext = { projectId: string; jobId: string; testNodeid?: string }
type TestReport = { report_complete?: boolean; error?: string; counts?: Record<string, number>; tests?: TestCase[]; execution?: { outcome?: string; exit_code?: number | null; stdout?: string; stderr?: string; duration_seconds?: number; backend?: string; output_truncated?: boolean } }
type CoverageReport = { report_complete?: boolean; percent?: number | null; error?: string; files?: Array<{ path: string; percent?: number | null; missing_lines?: number[] }> }
type MutationReport = { score?: number | null; error?: string; baseline?: { ok?: boolean }; baseline_ok?: boolean; counts?: Record<string, number>; results?: Array<{ id: string; file: string; line: number; operator: string; status: string; description?: string }> }
type Job<T = unknown> = { job_id: string; project_id: string; kind?: string; status: string; error?: string; report?: T | null; source_sha256?: string; created_at?: number; duration_seconds?: number | null }
type StageKey = 'analysis' | 'pytest' | 'coverage' | 'mutation' | 'report'
type StageStatus = 'waiting' | 'running' | 'completed' | 'failed' | 'skipped'
type Stage = { status: StageStatus; detail?: string; jobId?: string }
type Workflow = { projectId: string; sourceRevision?: string; startedAt: number; finishedAt?: number; state: 'running' | 'finished' | 'stopped'; stopRequested?: boolean; steps: Record<StageKey, Stage> }
type Results = { analysis: Analysis | null; pytest: Job<TestReport> | null; coverage: Job<CoverageReport> | null; mutation: Job<MutationReport> | null }
type StageDefinition = { key: StageKey; title: string; description: string }

const STEPS: StageDefinition[] = [
  { key: 'analysis', title: 'Check your code', description: 'Look for possible problems in your Python files.' },
  { key: 'pytest', title: 'Run automated tests', description: 'Use Docker to run the tests in your project.' },
  { key: 'coverage', title: 'Measure code tested', description: 'See how much production code your tests exercise.' },
  { key: 'mutation', title: 'Check test effectiveness', description: 'Check whether your tests can catch intentional bugs.' },
  { key: 'report', title: 'Prepare your results', description: 'Bring all available checks into one report.' },
]
const emptyResults = (): Results => ({ analysis: null, pytest: null, coverage: null, mutation: null })
const initialSteps = (): Record<StageKey, Stage> => ({
  analysis: { status: 'waiting' }, pytest: { status: 'waiting' }, coverage: { status: 'waiting' },
  mutation: { status: 'waiting' }, report: { status: 'waiting' },
})
const flowKey = (id: string) => `catch-v2-unified:${id}`
const START_OVER_SELECTION = '__start_over__'
const active = (status?: string) => status === 'running' || status === 'queued'
const isRecord = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
const niceName = (value: string) => value.replace(/\.zip$/i, '').replace(/[_-]+/g, ' ')
const safeNumber = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) ? value : null
const formatSeconds = (value: unknown) => safeNumber(value) !== null ? `${safeNumber(value)!.toFixed(1)}s` : 'Not available'
const severity = (item: Diagnostic) => String(item.severity ?? item.level ?? '').toLowerCase()
const isProblem = (item: Diagnostic) => ['error', 'fatal', 'critical', 'high', 'warning', 'warn', 'medium'].includes(severity(item))
const escapeHTML = (value: unknown): string => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]!)
const wait = (ms: number) => new Promise<void>(resolve => window.setTimeout(resolve, ms))

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response
  try { response = await fetch(path, { cache: 'no-store', ...options }) }
  catch { throw new Error('Cannot connect to CATCH. Make sure the backend is running on port 8765.') }
  const raw = await response.text()
  let parsed: unknown
  try { parsed = raw ? JSON.parse(raw) : null } catch { parsed = null }
  if (!response.ok) {
    const detail = isRecord(parsed) && typeof parsed.detail === 'string' ? parsed.detail : `Request failed (HTTP ${response.status}).`
    throw new Error(detail)
  }
  return parsed as T
}

function getSavedWorkflow(project: Project): Workflow | null {
  try {
    const raw = window.localStorage.getItem(flowKey(project.project_id))
    if (!raw) return null
    const data: unknown = JSON.parse(raw)
    if (!isRecord(data) || data.projectId !== project.project_id || !isRecord(data.steps)) return null
    if (project.source_sha256 && data.sourceRevision && project.source_sha256 !== data.sourceRevision) return null
    const rawSteps = data.steps
    const steps = initialSteps()
    for (const { key } of STEPS) {
      const value = rawSteps[key]
      if (isRecord(value) && ['waiting', 'running', 'completed', 'failed', 'skipped'].includes(String(value.status))) {
        steps[key] = {
          status: value.status as StageStatus,
          ...(typeof value.detail === 'string' ? { detail: value.detail } : {}),
          ...(typeof value.jobId === 'string' ? { jobId: value.jobId } : {}),
        }
      }
    }
    return {
      projectId: project.project_id, sourceRevision: typeof data.sourceRevision === 'string' ? data.sourceRevision : undefined,
      startedAt: typeof data.startedAt === 'number' ? data.startedAt : Date.now(),
      finishedAt: typeof data.finishedAt === 'number' ? data.finishedAt : undefined,
      state: data.state === 'running' || data.state === 'stopped' ? data.state : 'finished',
      stopRequested: data.stopRequested === true, steps,
    }
  } catch { return null }
}

// The backend accepts ZIP for new projects. Build a standard uncompressed ZIP for selected .py files.
// Keeping this local avoids adding a backend path or an unnecessary external dependency.
const encoder = new TextEncoder()
function crc32(data: Uint8Array): number {
  let crc = 0xffffffff
  for (const byte of data) {
    crc ^= byte
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0)
  }
  return (crc ^ 0xffffffff) >>> 0
}
function word16(view: DataView, offset: number, value: number) { view.setUint16(offset, value, true) }
function word32(view: DataView, offset: number, value: number) { view.setUint32(offset, value >>> 0, true) }
async function zipPythonFiles(files: File[]): Promise<File> {
  const parts: BlobPart[] = []
  const directory: BlobPart[] = []
  let offset = 0
  let centralSize = 0
  const seen = new Set<string>()
  for (const file of files) {
    const name = file.name.replaceAll('\\', '/')
    if (!name.toLowerCase().endsWith('.py') || name.includes('/') || name === '.' || name === '..') throw new Error('Choose Python .py files only, or upload a ZIP containing folders.')
    if (seen.has(name.toLowerCase())) throw new Error(`Duplicate filename: ${name}`)
    seen.add(name.toLowerCase())
    const content = new Uint8Array(await file.arrayBuffer())
    const encoded = encoder.encode(name)
    if (encoded.length > 65535 || content.length > 20 * 1024 * 1024) throw new Error('An individual file exceeds the supported size limit.')
    const crc = crc32(content)
    const local = new Uint8Array(30 + encoded.length)
    const lv = new DataView(local.buffer)
    word32(lv, 0, 0x04034b50); word16(lv, 4, 20); word16(lv, 6, 0x0800)
    word16(lv, 8, 0); word32(lv, 14, crc); word32(lv, 18, content.length)
    word32(lv, 22, content.length); word16(lv, 26, encoded.length)
    local.set(encoded, 30)
    parts.push(local, content)
    const central = new Uint8Array(46 + encoded.length)
    const cv = new DataView(central.buffer)
    word32(cv, 0, 0x02014b50); word16(cv, 4, 20); word16(cv, 6, 20)
    word16(cv, 8, 0x0800); word16(cv, 10, 0); word32(cv, 16, crc)
    word32(cv, 20, content.length); word32(cv, 24, content.length)
    word16(cv, 28, encoded.length); word32(cv, 42, offset)
    central.set(encoded, 46)
    directory.push(central)
    centralSize += central.length
    offset += local.length + content.length
  }
  const end = new Uint8Array(22)
  const ev = new DataView(end.buffer)
  word32(ev, 0, 0x06054b50); word16(ev, 8, files.length); word16(ev, 10, files.length)
  word32(ev, 12, centralSize); word32(ev, 16, offset)
  const archive = new Blob([...parts, ...directory, end], { type: 'application/zip' })
  if (archive.size > 25 * 1024 * 1024) throw new Error('The upload exceeds 25 MB. Use a smaller project.')
  return new File([archive], 'python-files.zip', { type: 'application/zip' })
}

function StateSymbol({ state }: { state: StageStatus }) {
  if (state === 'completed') return <Check size={17} />
  if (state === 'failed') return <XCircle size={17} />
  if (state === 'skipped') return <Square size={13} />
  if (state === 'running') return <LoaderCircle size={17} className="spin" />
  return <Clock3 size={16} />
}
function MiniMetric({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: string; tone?: 'good' | 'bad' }) {
  return <div className="mini-metric"><div className="mini-label">{label}</div><div className={`mini-value ${tone || ''}`}>{value}</div>{hint && <div className="mini-hint">{hint}</div>}</div>
}
function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [results, setResults] = useState<Results>(emptyResults)
  const [files, setFiles] = useState<FileEntry[]>([])
  const [workflow, setWorkflow] = useState<Workflow | null>(null)
  const [booting, setBooting] = useState(true)
  const [online, setOnline] = useState<boolean | null>(null)
  const [loadingProject, setLoadingProject] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [managing, setManaging] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [selectedUpload, setSelectedUpload] = useState<File[]>([])
  const [aiConsent, setAiConsent] = useState(false)
  const [aiModel, setAiModel] = useState('gpt-oss:20b')
  const [aiLoading, setAiLoading] = useState(false)
  const [aiContent, setAiContent] = useState<Record<string, unknown> | null>(null)
  const [chatStatus, setChatStatus] = useState<'checking' | 'ready' | 'offline'>('checking')
  const [chatInput, setChatInput] = useState('')
  const [chatMessages, setChatMessages] = useState<Array<{ role: 'user' | 'assistant'; content: string }>>([])
  const [chatBusy, setChatBusy] = useState(false)
  const [chatError, setChatError] = useState('')
  const [chatContext, setChatContext] = useState<DebugContext | null>(null)
  const chatVersion = useRef(0)
  const refreshAI = useCallback(async () => {
    try {
      const status = await request<{ available: boolean }>('/api/ai/status')
      setChatStatus(status.available ? 'ready' : 'offline')
    } catch { setChatStatus('offline') }
  }, [])
  useEffect(() => { void refreshAI() }, [refreshAI])
  const sendChat = async () => {
    const message = chatInput.trim()
    if (!message || chatBusy || chatStatus !== 'ready') return
    const version = chatVersion.current
    const history = chatMessages.slice(-10)
    setChatMessages(prev => [...prev, { role: 'user', content: message }])
    setChatInput('')
    setChatError('')
    setChatBusy(true)
    try {
      const answer = await request<{ reply: string }>('/api/ai/chat', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message, history, ...(chatContext ? { project_id: chatContext.projectId, job_id: chatContext.jobId, test_nodeid: chatContext.testNodeid } : {}) }),
      })
      if (chatVersion.current === version) setChatMessages(prev => [...prev, { role: 'assistant', content: answer.reply }])
    } catch (err) { if (chatVersion.current === version) setChatError(err instanceof Error ? err.message : 'AI request failed.') }
    finally { if (chatVersion.current === version) setChatBusy(false) }
  }

  const explainFailure = async (testNodeid?: string) => {
    const job = results.pytest
    if (!selectedId || !job || chatBusy || chatStatus !== 'ready' || workflow?.state === 'running') return
    const version = ++chatVersion.current
    const context: DebugContext = { projectId: selectedId, jobId: job.job_id, ...(testNodeid ? { testNodeid } : {}) }
    const message = testNodeid ? 'Explain why this failed test failed, and propose the smallest possible fix with a code example.' : 'Explain the failures in this test run and suggest the smallest safe fixes, prioritizing their root causes.'
    setChatContext(context)
    setChatMessages([{ role: 'user', content: `${testNodeid ? `Failed test: ${testNodeid}` : 'Current failing test run'} — Explain error & suggest fix` }])
    setChatError('')
    setChatInput('')
    setChatBusy(true)
    document.getElementById('catch-ai-chat-heading')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    try {
      const answer = await request<{ reply: string }>('/api/ai/chat', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message, history: [], project_id: context.projectId, job_id: context.jobId, test_nodeid: context.testNodeid }),
      })
      if (chatVersion.current === version) setChatMessages(prev => [...prev, { role: 'assistant', content: answer.reply }])
    } catch (cause) {
      if (chatVersion.current === version) setChatError(cause instanceof Error ? cause.message : 'Local AI could not explain these results.')
    } finally {
      if (chatVersion.current === version) setChatBusy(false)
    }
  }
  const inputRef = useRef<HTMLInputElement | null>(null)
  const updateRef = useRef<HTMLInputElement | null>(null)
  const flowRef = useRef<Workflow | null>(null)
  const projectRef = useRef('')
  const pipelineLock = useRef<string | null>(null)
  const resultsRef = useRef<Results>(emptyResults())
  const filesRef = useRef<FileEntry[]>([])
  const loadedRef = useRef(0)
  const stopRef = useRef(false)

  const selected = projects.find(p => p.project_id === selectedId)
  const currentFlow = workflow?.projectId === selectedId ? workflow : null
  const running = currentFlow?.state === 'running'
  const diagnostics = Array.isArray(results.analysis?.diagnostics) ? results.analysis.diagnostics : []
  const problems = diagnostics.filter(isProblem)
  const testReport: TestReport | null = isRecord(results.pytest?.report) ? results.pytest!.report as TestReport : null
  const testCounts = isRecord(testReport?.counts) ? testReport.counts : {}
  const passes = typeof testCounts.passed === 'number' ? testCounts.passed : 0
  const failures = typeof testCounts.failed === 'number' ? testCounts.failed : 0
  const testCases = Array.isArray(testReport?.tests) ? testReport.tests : []
  const failedCases = testCases.filter(item => item.outcome === 'failed' || item.outcome === 'error')
  const testExitCode = testReport?.execution?.exit_code
  const testHasError = !!results.pytest && (failedCases.length > 0 || failures > 0 || results.pytest.status === 'error' ||
    (typeof testExitCode === 'number' && testExitCode !== 0 && testExitCode !== 5))
  const executionLogs = [
    `Project test run: ${results.pytest?.job_id ?? 'Unavailable'}`,
    testReport?.execution?.stdout ? `STANDARD OUTPUT\n${testReport.execution.stdout}` : '',
    testReport?.execution?.stderr ? `STANDARD ERROR\n${testReport.execution.stderr}` : '',
    results.pytest?.error || testReport?.error ? `EXECUTION ERROR\n${results.pytest?.error || testReport?.error}` : '',
    !testReport?.execution?.stdout && !testReport?.execution?.stderr ? failedCases.map(item => `${item.nodeid}\n${item.message ?? ''}`).join('\n\n') : '',
  ].filter(Boolean).join('\n\n')
  const coverageReport: CoverageReport | null = isRecord(results.coverage?.report) ? results.coverage!.report as CoverageReport : null
  const mutationReport: MutationReport | null = isRecord(results.mutation?.report) ? results.mutation!.report as MutationReport : null
  const coveragePercent = safeNumber(coverageReport?.percent)
  const mutationScore = safeNumber(mutationReport?.score)
  const anyCheckFailures = !!currentFlow && STEPS.some(step => currentFlow.steps[step.key].status === 'failed')
  const anySkipped = !!currentFlow && STEPS.some(step => currentFlow.steps[step.key].status === 'skipped')
  const hasSavedResults = !!(results.pytest || results.coverage || results.mutation)
  const showResults = !!currentFlow && currentFlow.state !== 'running' || hasSavedResults

  function setData(next: Results | ((previous: Results) => Results)) {
    const value = typeof next === 'function' ? next(resultsRef.current) : next
    resultsRef.current = value
    setResults(value)
  }
  function remember(next: Workflow) {
    flowRef.current = next
    setWorkflow(next)
    try { window.localStorage.setItem(flowKey(next.projectId), JSON.stringify(next)) } catch { /* Storage may be disabled. */ }
  }
  function patchWorkflow(step: StageKey, stage: Stage, forProject?: string): Workflow | null {
    const prev = flowRef.current
    if (!prev || (forProject && (prev.projectId !== forProject || !isCurrent(forProject)))) return null
    const next = { ...prev, steps: { ...prev.steps, [step]: { ...prev.steps[step], ...stage } } }
    remember(next)
    return next
  }
  function finishWorkflow(state: 'finished' | 'stopped' = 'finished') {
    const previous = flowRef.current
    if (!previous) return
    const steps = { ...previous.steps }
    for (const { key } of STEPS) if (steps[key].status === 'waiting') steps[key] = { status: 'skipped', detail: state === 'stopped' ? 'Stopped before this check.' : 'This check was not available.' }
    remember({ ...previous, steps, finishedAt: Date.now(), state })
  }
  function isCurrent(id: string) { return projectRef.current === id }

  const openProject = useCallback(async (id: string, available: Project[]) => {
    const version = ++loadedRef.current
    projectRef.current = id
    setSelectedId(id)
    setLoadingProject(!!id)
    setError('')
    setNotice('')
    setAiContent(null)
    chatVersion.current += 1
    setChatContext(null)
    setChatMessages([])
    setChatBusy(false)
    setChatError('')
    if (!id) { setData(emptyResults()); setFiles([]); filesRef.current = []; flowRef.current = null; setWorkflow(null); setLoadingProject(false); return }
    const project = available.find(item => item.project_id === id)
    if (!project) { setLoadingProject(false); return }
    try { window.localStorage.setItem('catch-v2-selected-project', id) } catch { /* Optional convenience. */ }
    const saved = getSavedWorkflow(project)
    flowRef.current = saved
    setWorkflow(saved)
    setData(emptyResults())
    setFiles([])
    filesRef.current = []
    try {
      const [report, tree, history] = await Promise.all([
        request<Analysis>(`/api/reports/${encodeURIComponent(id)}`),
        request<{ files?: FileEntry[] }>(`/api/projects/${encodeURIComponent(id)}/files`),
        request<{ jobs?: Job[] }>(`/api/projects/${encodeURIComponent(id)}/history`),
      ])
      if (version !== loadedRef.current) return
      const entries = Array.isArray(tree.files) ? tree.files : []
      filesRef.current = entries
      setFiles(entries)
      const jobs = Array.isArray(history.jobs) ? history.jobs : []
      const loadJob = async <T,>(key: 'pytest' | 'coverage' | 'mutation'): Promise<Job<T> | null> => {
        const boundId = saved?.steps[key].jobId
        const latest = boundId ? jobs.find(item => item.job_id === boundId) : jobs.find(item => (item.kind ?? 'pytest') === key && (!project.source_sha256 || !item.source_sha256 || project.source_sha256 === item.source_sha256))
        if (!latest) return null
        try { return await request<Job<T>>(`/api/jobs/${encodeURIComponent(latest.job_id)}`) } catch { return null }
      }
      const [pytest, coverage, mutation] = await Promise.all([
        loadJob<TestReport>('pytest'), loadJob<CoverageReport>('coverage'), loadJob<MutationReport>('mutation'),
      ])
      if (version !== loadedRef.current) return
      setData({ analysis: report, pytest, coverage, mutation })
    } catch (cause) {
      if (version === loadedRef.current) setError(cause instanceof Error ? cause.message : 'Could not open this project.')
    } finally { if (version === loadedRef.current) setLoadingProject(false) }
  }, [])

  useEffect(() => {
    let cancelled = false
    void request<{ projects?: Project[] }>('/api/projects').then(async data => {
      if (cancelled) return
      setOnline(true)
      const list = Array.isArray(data.projects) ? data.projects : []
      setProjects(list)
      let preferred = ''
      try { preferred = window.localStorage.getItem('catch-v2-selected-project') || '' } catch { /* No storage. */ }
      const id = preferred === START_OVER_SELECTION ? '' : list.some(p => p.project_id === preferred) ? preferred : list[0]?.project_id ?? ''
      await openProject(id, list)
    }).catch(cause => { if (!cancelled) { setOnline(false); setError(cause instanceof Error ? cause.message : 'Cannot load projects.') } })
      .finally(() => { if (!cancelled) setBooting(false) })
    return () => { cancelled = true }
  }, [openProject])

  async function pollJob(projectId: string, jobId: string, revision?: string): Promise<Job> {
    const deadline = Date.now() + 30 * 60 * 1000
    let consecutiveErrors = 0
    while (Date.now() < deadline) {
      if (!isCurrent(projectId)) throw new Error('Project changed. Return to this project to resume analysis.')
      try {
        const job = await request<Job>(`/api/jobs/${encodeURIComponent(jobId)}`)
        if (revision && job.source_sha256 && revision !== job.source_sha256) throw new Error('Project files changed during testing. Please run a new analysis.')
        if (!active(job.status)) return job
        consecutiveErrors = 0
      } catch (cause) {
        consecutiveErrors += 1
        if (consecutiveErrors >= 4) throw cause
      }
      await wait(1600)
    }
    throw new Error('The check is taking unusually long. You can refresh and resume it from this project.')
  }

  async function runBackendStep(projectId: string, step: 'pytest' | 'coverage' | 'mutation'): Promise<Job> {
    const previous = flowRef.current?.steps[step]
    let id = previous?.jobId
    if (!id && previous?.status === 'running') {
      // Resume a job already accepted by the server before trying to create another.
      try {
        const history = await request<{ jobs?: Job[] }>(`/api/projects/${encodeURIComponent(projectId)}/history`)
        const prior = (history.jobs ?? []).find(job => (job.kind ?? 'pytest') === step &&
          (job.created_at ?? 0) * 1000 >= (flowRef.current?.startedAt ?? Date.now()) - 3000 &&
          (!flowRef.current?.sourceRevision || !job.source_sha256 || flowRef.current.sourceRevision === job.source_sha256))
        if (prior) id = prior.job_id
      } catch { /* The normal API error handling below will report a persistent failure. */ }
    }
    if (!id) {
      const path = step === 'pytest' ? 'run' : step === 'mutation' ? 'mutations' : 'coverage'
      const options: RequestInit = { method: 'POST' }
      if (step === 'mutation') {
        options.headers = { 'Content-Type': 'application/json' }
        options.body = JSON.stringify({ max_mutants: 8, max_per_file: 4, timeout_seconds: 30 })
      }
      try {
        const created = await request<{ job_id: string }>(`/api/projects/${encodeURIComponent(projectId)}/${path}`, options)
        if (!created.job_id) throw new Error('The server did not return a job ID.')
        id = created.job_id
      } catch (cause) {
        // A page refresh can happen between the server queuing the job and saving its ID.
        // Recover the actual recent job rather than submitting an unsafe duplicate.
        const history = await request<{ jobs?: Job[] }>(`/api/projects/${encodeURIComponent(projectId)}/history`)
        const last = (history.jobs ?? []).find(job => (job.kind ?? 'pytest') === step &&
          (job.created_at ?? 0) * 1000 >= (flowRef.current?.startedAt ?? Date.now()) - 3000 &&
          (!flowRef.current?.sourceRevision || !job.source_sha256 || flowRef.current.sourceRevision === job.source_sha256))
        if (!last) throw cause
        id = last.job_id
      }
      if (!isCurrent(projectId)) throw new Error('Project changed. Return to this project to resume analysis.')
      patchWorkflow(step, { status: 'running', jobId: id, detail: 'Running in the Docker sandbox…' }, projectId)
    }
    if (id && !previous?.jobId && isCurrent(projectId)) patchWorkflow(step, { status: 'running', jobId: id, detail: 'Reading the saved Docker job…' }, projectId)
    const job = await pollJob(projectId, id, flowRef.current?.sourceRevision)
    if (isCurrent(projectId)) {
      if (step === 'pytest') setData(current => ({ ...current, pytest: job as Job<TestReport> }))
      if (step === 'coverage') setData(current => ({ ...current, coverage: job as Job<CoverageReport> }))
      if (step === 'mutation') setData(current => ({ ...current, mutation: job as Job<MutationReport> }))
    }
    return job
  }

  async function runPipeline(projectId: string) {
    if (pipelineLock.current) return
    if (!flowRef.current || flowRef.current.projectId !== projectId || flowRef.current.state !== 'running') return
    pipelineLock.current = projectId
    try {
      if (!isCurrent(projectId)) return
      const allStages: StageKey[] = ['analysis', 'pytest', 'coverage', 'mutation', 'report']
      for (const key of allStages) {
        if (!isCurrent(projectId)) return
        const current = flowRef.current
        if (!current || current.projectId !== projectId || current.state !== 'running') return
        const existing = current.steps[key]
        if (existing.status !== 'waiting' && existing.status !== 'running') continue
        if (current.stopRequested || stopRef.current) {
          // A running Docker job cannot be force-stopped by this API. If this page
          // was refreshed during a stop request, collect the in-flight result first.
          if (existing.status === 'running' && existing.jobId && key !== 'analysis' && key !== 'report') {
            try {
              const job = await pollJob(projectId, existing.jobId, current.sourceRevision)
              if (isCurrent(projectId)) {
                if (key === 'pytest') setData(data => ({ ...data, pytest: job as Job<TestReport> }))
                if (key === 'coverage') setData(data => ({ ...data, coverage: job as Job<CoverageReport> }))
                if (key === 'mutation') setData(data => ({ ...data, mutation: job as Job<MutationReport> }))
                patchWorkflow(key, { status: job.status === 'completed' ? 'completed' : 'failed', detail: job.status === 'completed' ? 'Finished before the stop request took effect.' : job.error || 'The check was interrupted.' }, projectId)
              }
            } catch (cause) {
              patchWorkflow(key, { status: 'failed', detail: cause instanceof Error ? cause.message : 'Could not collect the final job status.' }, projectId)
            }
          }
          if (isCurrent(projectId)) finishWorkflow('stopped')
          return
        }
        patchWorkflow(key, { ...existing, status: 'running', detail: key === 'report' ? 'Collecting the results…' : 'Working…' }, projectId)
        try {
          if (key === 'analysis') {
            const analysis = await request<Analysis>(`/api/reports/${encodeURIComponent(projectId)}`)
            if (!isRecord(analysis)) throw new Error('The code-check report was incomplete.')
            if (isCurrent(projectId)) setData(data => ({ ...data, analysis }))
            patchWorkflow(key, { status: 'completed', detail: 'Code checks are up to date with the uploaded files.' }, projectId)
          } else if (key === 'pytest') {
            const sourceFiles = filesRef.current
            const testFiles = sourceFiles.filter(entry => /(^|\/)(test_[^/]*\.py|[^/]*_test\.py)$/i.test(entry.path))
            if (sourceFiles.length && !testFiles.length) {
              patchWorkflow(key, { status: 'skipped', detail: 'No pytest test files found. Add files named test_*.py or *_test.py to run automated tests.' }, projectId)
              continue
            }
            const job = await runBackendStep(projectId, key)
            const r = isRecord(job.report) ? job.report as TestReport : null
            const exit = r?.execution?.exit_code
            const collected = Array.isArray(r?.tests) ? r.tests.length : 0
            if (job.status === 'cancelled') patchWorkflow(key, { status: 'skipped', detail: 'Queued test run cancelled.' }, projectId)
            else if (exit === 5 || (job.status === 'completed' && collected === 0 && Object.values(r?.counts ?? {}).every(v => v === 0))) {
              patchWorkflow(key, { status: 'skipped', detail: 'Pytest did not discover any automated tests.' }, projectId)
            } else if (job.status !== 'completed' || !r?.report_complete || exit !== 0) {
              const failed = safeNumber(r?.counts?.failed) ?? 0
              patchWorkflow(key, { status: 'failed', detail: failed > 0 ? `${failed} test${failed === 1 ? '' : 's'} failed. See the details below.` : job.error || r?.error || 'Tests did not finish successfully.' }, projectId)
            } else {
              const passed = safeNumber(r.counts?.passed) ?? 0
              patchWorkflow(key, { status: 'completed', detail: `${passed} test${passed === 1 ? '' : 's'} passed.` }, projectId)
            }
          } else if (key === 'coverage' || key === 'mutation') {
            const tests = flowRef.current?.steps.pytest
            if (tests?.status !== 'completed') {
              patchWorkflow(key, { status: 'skipped', detail: 'A passing automated test run is needed first.' }, projectId)
              continue
            }
            const job = await runBackendStep(projectId, key)
            const r = isRecord(job.report) ? job.report : null
            const complete = key === 'coverage' ? r?.report_complete === true : job.status === 'completed'
            if (job.status === 'cancelled') patchWorkflow(key, { status: 'skipped', detail: 'Queued check cancelled.' }, projectId)
            else if (job.status !== 'completed' || !complete) {
              patchWorkflow(key, { status: 'failed', detail: job.error || (typeof r?.error === 'string' ? r.error : 'This check could not complete.') }, projectId)
            } else {
              const score = key === 'coverage' ? safeNumber(r?.percent) : safeNumber(r?.score)
              patchWorkflow(key, { status: 'completed', detail: score !== null ? `${score.toFixed(1)}% — open detailed results for context.` : 'Check completed; percentage unavailable.' }, projectId)
            }
          } else {
            patchWorkflow('report', { status: 'completed', detail: 'Your combined results are ready below.' }, projectId)
          }
        } catch (cause) {
          if (!isCurrent(projectId)) return
          patchWorkflow(key, { status: 'failed', detail: cause instanceof Error ? cause.message : 'This check could not finish.' }, projectId)
          // Continue to independent checks, but skip checks requiring a passing pytest baseline.
        }
      }
      if (isCurrent(projectId)) finishWorkflow(flowRef.current?.stopRequested || stopRef.current ? 'stopped' : 'finished')
    } finally {
      pipelineLock.current = null
      // If the user changed projects while a check was running, resume the newly
      // selected project once the old coordinator has fully released its lock.
      const pending = flowRef.current
      if (pending && pending.state === 'running' && isCurrent(pending.projectId)) {
        window.queueMicrotask(() => { if (!pipelineLock.current) void runPipeline(pending.projectId) })
      }
    }
  }

  useEffect(() => {
    if (!booting && !loadingProject && selectedId && currentFlow?.state === 'running' && !pipelineLock.current) {
      void runPipeline(selectedId)
    }
    // Workflow transitions are intentionally handled by one continuous orchestrator.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [booting, loadingProject, selectedId, currentFlow?.state])

  function startAnalysis() {
    if (!selected || uploading || managing || loadingProject || running || pipelineLock.current) return
    stopRef.current = false
    setError('')
    setNotice('')
    setAiContent(null)
    chatVersion.current += 1
    setChatContext(null)
    setChatMessages([])
    setChatBusy(false)
    setChatError('')
    setData(data => ({ ...data, pytest: null, coverage: null, mutation: null }))
    const next: Workflow = { projectId: selected.project_id, sourceRevision: selected.source_sha256, startedAt: Date.now(), state: 'running', steps: initialSteps() }
    remember(next)
    void runPipeline(selected.project_id)
  }

  async function stopAfterCurrent() {
    if (!running || !flowRef.current) return
    stopRef.current = true
    const next = { ...flowRef.current, stopRequested: true }
    remember(next)
    setNotice('CATCH will stop after the current check. Docker tasks already running cannot be interrupted safely.')
    const stage = STEPS.find(item => next.steps[item.key].status === 'running')
    const jobId = stage && next.steps[stage.key].jobId
    if (jobId && stage) {
      try {
        const job = await request<Job>(`/api/jobs/${encodeURIComponent(jobId)}`)
        if (job.status === 'queued') await request(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' })
      } catch { /* Running jobs must finish safely. */ }
    }
  }

  function startOver() {
    if (running || uploading || managing || loadingProject || booting) return
    // The previous projects, reports, Docker jobs, and saved workflows remain on disk.
    // Only the active selection and temporary UI state are cleared.
    stopRef.current = false
    setSelectedUpload([])
    setAiConsent(false)
    setAiContent(null)
    if (inputRef.current) inputRef.current.value = ''
    try { window.localStorage.setItem('catch-v2-selected-project', START_OVER_SELECTION) } catch { /* Optional convenience. */ }
    void openProject('', projects)
    window.scrollTo({ top: 0, behavior: 'smooth' })
    // Let the user pick another ZIP or Python files directly from this click.
    inputRef.current?.click()
  }

  async function uploadProject(event: ChangeEvent<HTMLInputElement>) {
    const chosen = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (!chosen.length) return
    setSelectedUpload(chosen)
    setError('')
    if (running || uploading || managing) return
    setUploading(true)
    try {
      const zipped = chosen.length === 1 && chosen[0].name.toLowerCase().endsWith('.zip')
        ? chosen[0]
        : await zipPythonFiles(chosen)
      if (!zipped.name.toLowerCase().endsWith('.zip') || (chosen.length > 1 && chosen.some(f => f.name.toLowerCase().endsWith('.zip')))) {
        throw new Error('Choose one ZIP, or select Python .py files.')
      }
      if (zipped.size > 25 * 1024 * 1024) throw new Error('The ZIP exceeds the 25 MB upload limit.')
      const form = new FormData()
      form.append('file', zipped)
      const outcome = await request<{ project_id?: string; report_id?: string }>('/api/analyze', { method: 'POST', body: form })
      const projectId = outcome.project_id ?? outcome.report_id
      if (!projectId) throw new Error('CATCH did not return a project ID after uploading.')
      const response = await request<{ projects?: Project[] }>('/api/projects')
      const list = Array.isArray(response.projects) ? response.projects : []
      setProjects(list)
      await openProject(projectId, list)
      setNotice('Project uploaded and code checked. Press Run Full Analysis to run the remaining checks.')
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Upload failed.') }
    finally { setUploading(false); setSelectedUpload([]) }
  }

  async function changeProject(action: 'rename' | 'delete' | 'clear') {
    if (!selected || managing || running) return
    const id = selected.project_id
    let name: string | null = null
    if (action === 'rename') {
      name = window.prompt('New project name:', niceName(selected.name))
      if (name === null || !name.trim()) return
    }
    if (action === 'delete' && !window.confirm(`Permanently delete "${niceName(selected.name)}" and all its saved results? This cannot be undone.`)) return
    if (action === 'clear' && !window.confirm('Delete this project\'s previous test results? Your source files and code checks will be kept.')) return
    setManaging(true); setError('')
    try {
      if (action === 'rename') await request(`/api/projects/${encodeURIComponent(id)}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: name!.trim() }) })
      if (action === 'delete') await request(`/api/projects/${encodeURIComponent(id)}`, { method: 'DELETE' })
      if (action === 'clear') await request(`/api/projects/${encodeURIComponent(id)}/results`, { method: 'DELETE' })
      if (action !== 'rename') { try { localStorage.removeItem(flowKey(id)) } catch { /* optional */ } }
      const listing = await request<{ projects?: Project[] }>('/api/projects')
      const list = Array.isArray(listing.projects) ? listing.projects : []
      setProjects(list)
      await openProject(action === 'delete' ? (list[0]?.project_id ?? '') : id, list)
      setNotice(action === 'rename' ? 'Project renamed.' : action === 'clear' ? 'Previous test results cleared.' : 'Project deleted.')
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Project update failed.') }
    finally { setManaging(false) }
  }

  async function mergeFiles(event: ChangeEvent<HTMLInputElement>) {
    const chosen = Array.from(event.target.files ?? [])
    event.target.value = ''
    if (!selected || !chosen.length || running || managing) return
    if (!window.confirm(`Add or replace ${chosen.length} file${chosen.length === 1 ? '' : 's'} in this project? Previous test results will be cleared.`)) return
    const onlyZip = chosen.length === 1 && chosen[0].name.toLowerCase().endsWith('.zip')
    if (!onlyZip && chosen.some(file => !file.name.toLowerCase().endsWith('.py'))) { setError('Choose a single ZIP archive or Python .py files.'); return }
    setManaging(true); setError('')
    try {
      const batch = chosen.length > 1
      const form = new FormData()
      for (const file of chosen) form.append(batch ? 'files' : 'file', file)
      await request(`/api/projects/${encodeURIComponent(selected.project_id)}/files${batch ? '/batch' : ''}`, { method: 'POST', body: form })
      try { localStorage.removeItem(flowKey(selected.project_id)) } catch { /* optional */ }
      const listing = await request<{ projects?: Project[] }>('/api/projects')
      const list = Array.isArray(listing.projects) ? listing.projects : []
      setProjects(list)
      await openProject(selected.project_id, list)
      setNotice('Project files updated. Run Full Analysis to check this version.')
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'File update failed.') }
    finally { setManaging(false) }
  }

  async function removeFile(path: string) {
    if (!selected || running || managing || !window.confirm(`Remove ${path} from the project? Previous test results will be cleared.`)) return
    setManaging(true); setError('')
    try {
      await request(`/api/projects/${encodeURIComponent(selected.project_id)}/files/${path.split('/').map(encodeURIComponent).join('/')}`, { method: 'DELETE' })
      try { localStorage.removeItem(flowKey(selected.project_id)) } catch { /* optional */ }
      const listing = await request<{ projects?: Project[] }>('/api/projects')
      const list = Array.isArray(listing.projects) ? listing.projects : []
      setProjects(list)
      await openProject(selected.project_id, list)
      setNotice('File removed. The previous results were cleared.')
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not remove the file.') }
    finally { setManaging(false) }
  }

  function downloadReport() {
    if (!selected || !showResults) return
    const sections: string[] = []
    const add = (title: string, body: string) => sections.push(`<section><h2>${escapeHTML(title)}</h2>${body}</section>`)
    if (currentFlow) add('Check progress', `<ul>${STEPS.map(item => `<li><strong>${escapeHTML(item.title)}</strong> — ${escapeHTML(currentFlow.steps[item.key].status)}. ${escapeHTML(currentFlow.steps[item.key].detail ?? '')}</li>`).join('')}</ul>`)
    add('Summary', `<p>Code issues: ${problems.length}. Tests passed: ${passes}. Tests failed: ${failures}. Code coverage: ${coveragePercent === null ? 'Unavailable' : coveragePercent.toFixed(1) + '%'}. Test effectiveness: ${mutationScore === null ? 'Unavailable' : mutationScore.toFixed(1) + '%'}.</p>`)
    if (diagnostics.length) add('Code issues', `<ul>${diagnostics.map(item => `<li>${escapeHTML(item.code ?? item.rule ?? 'Check')}: ${escapeHTML(item.message ?? item.description ?? '')} ${escapeHTML(item.path ?? item.file ?? '')}</li>`).join('')}</ul>`)
    if (testCases.length) add('Automated test results', `<ul>${testCases.map(t => `<li>${escapeHTML(t.nodeid)}: ${escapeHTML(t.outcome)}. ${escapeHTML(t.message)}</li>`).join('')}</ul>`)
    if (coverageReport?.files?.length) add('Code coverage by file', `<ul>${coverageReport.files.map(item => `<li>${escapeHTML(item.path)}: ${safeNumber(item.percent) === null ? 'Not measured' : item.percent!.toFixed(1) + '%'}</li>`).join('')}</ul>`)
    if (mutationReport?.results?.length) add('Test effectiveness details', `<ul>${mutationReport.results.map(item => `<li>${escapeHTML(item.file)}:${escapeHTML(item.line)} — ${escapeHTML(item.operator)} — ${escapeHTML(item.status)}</li>`).join('')}</ul>`)
    const doc = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CATCH report — ${escapeHTML(selected.name)}</title><style>body{background:#090909;color:#f5f5f5;font:16px/1.65 system-ui,sans-serif;margin:0 auto;max-width:900px;padding:44px 22px}h1{color:#facc15}h2{font-size:19px}section{background:#171717;border:1px solid #343434;padding:23px;border-radius:14px;margin:18px 0}li{margin:9px 0;overflow-wrap:anywhere}small{color:#aaa}@media print{body{background:white;color:black}section{background:white}}</style></head><body><h1>CATCH — Project report</h1><p>${escapeHTML(niceName(selected.name))}</p><small>Generated ${escapeHTML(new Date().toLocaleString())}. Results come from real CATCH backend checks; missing checks are not treated as passes.</small>${sections.join('')}</body></html>`
    const blob = new Blob([doc], { type: 'text/html;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a'); link.href = url; link.download = `catch-report-${selected.project_id.slice(0, 8)}.html`
    document.body.append(link); link.click(); link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 5000)
  }

  async function askAI() {
    if (!selected || !aiConsent || !results.pytest || failures < 1 || aiLoading) return
    setAiLoading(true); setAiContent(null); setError('')
    try {
      const response = await request<Record<string, unknown>>(`/api/projects/${encodeURIComponent(selected.project_id)}/ai/explain`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ consent: true, model: aiModel, job_id: results.pytest.job_id }),
      })
      setAiContent(response)
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Local AI unavailable.') }
    finally { setAiLoading(false) }
  }

  const analyzedFiles = Array.isArray(results.analysis?.files) ? results.analysis.files.length : (selected?.file_count ?? files.length)
  const done = currentFlow?.state === 'finished' || currentFlow?.state === 'stopped'
  const testStatusAvailable = results.pytest && !active(results.pytest.status)
  const diagnosisHeading = !selected ? 'Start with your Python code' : running ? 'Checking your project…' : done
    ? anyCheckFailures ? 'Your results are ready — some checks need attention' : 'Your results are ready' : 'Ready to check your project'
  const statusText = currentFlow?.state === 'stopped' ? 'Analysis stopped early. Your completed checks are saved.'
    : anyCheckFailures ? 'Some checks failed. Review the details below to understand why.'
      : anySkipped ? 'Completed the available checks. Some steps were skipped; see why below.'
        : 'All available checks completed. Review your project summary below.'

  return <div className="catch-app">
    <header className="site-header"><div className="header-inner">
      <div className="brand"><span className="brand-icon"><Activity size={23} strokeWidth={2.5}/></span><div><strong>CATCH</strong><small>Python testing made simple</small></div></div>
      <div className="header-note"><span className={`status-dot ${online === false ? 'offline' : ''}`}/><span>{online === false ? 'Backend offline' : online ? 'Backend connected' : 'Local workspace'}</span></div>
    </div></header>
    <main className="workspace">
      <section className="hero" aria-labelledby="hero-heading">
        <div className="eyebrow"><Sparkles size={14}/> SIMPLER TESTING, CLEARER ANSWERS</div>
        <h1 id="hero-heading">{diagnosisHeading}</h1>
        <p>{!selected ? 'Upload a Python project, run your checks, and understand the results — all in one place.' : running ? 'CATCH is running the available checks in order using your real code.' : done ? statusText : 'One click will run the checks your project supports. No setup decisions needed.'}</p>
      </section>

      {(error || notice) && <div className={`message ${error ? 'message-error' : 'message-info'}`} role={error ? 'alert' : 'status'}>
        {error ? <AlertCircle size={18}/> : <Info size={18}/>}<span>{error || notice}</span>
        {error && <button className="dismiss" type="button" aria-label="Dismiss error" onClick={() => setError('')}>×</button>}
      </div>}

      <section className="surface project-surface" aria-label="Your Python project">
        <div className="section-head"><div><div className="section-eyebrow">STEP 1</div><h2>Your project</h2><p>Choose an existing project or upload your Python files.</p></div><div className="step-circle">01</div></div>
        {booting ? <div className="waiting"><LoaderCircle className="spin" size={20}/> Loading projects…</div> : <>
          {projects.length > 0 && <div className="project-switch"><label htmlFor="project-picker">Current project</label><select id="project-picker" value={selectedId} disabled={uploading || managing || loadingProject || running} onChange={(event: ChangeEvent<HTMLSelectElement>) => { stopRef.current = false; void openProject(event.target.value, projects) }}>
            <option value="">Choose a saved project, or upload a new one</option>
            {projects.map(project => <option key={project.project_id} value={project.project_id}>{niceName(project.name)} · {project.file_count ?? '?'} files · {project.created_at ? new Date(project.created_at * 1000).toLocaleString() : 'saved'}</option>)}
          </select></div>}
          {selected && !loadingProject && <div className="selected-project"><div className="file-symbol"><FileCode2 size={22}/></div><div className="file-identity"><strong>{niceName(selected.name)}</strong><small>{selected.file_count ?? files.length} files · Secure local project</small></div><CheckCircle2 size={20} className="good"/></div>}
          <input ref={inputRef} className="screen-reader" type="file" multiple accept=".zip,.py,application/zip" aria-label="Upload a ZIP archive or Python files" onChange={(event: ChangeEvent<HTMLInputElement>) => void uploadProject(event)}/>
          <button type="button" className={`upload-zone ${selected ? 'upload-compact' : ''}`} disabled={uploading || managing || running || loadingProject} onClick={() => inputRef.current?.click()}>
            {uploading ? <LoaderCircle className="spin" size={25}/> : <UploadCloud size={27}/>}
            <span className="upload-title">{uploading ? 'Uploading and checking your files…' : selected ? 'Upload another project' : 'Upload your Python project'}</span>
            <span className="upload-description">Choose one ZIP archive, or multiple Python .py files (up to 25 MB).</span>
            <span className="upload-cta">{uploading ? 'Uploading…' : <><Plus size={16}/> Choose files</>}</span>
          </button>
          {!!selectedUpload.length && uploading && <div className="fine-print">Uploading {selectedUpload.map(item => item.name).join(', ')}</div>}
          {selected && !loadingProject && <section className="project-management" aria-labelledby="project-management-title">
            <div className="project-management-heading">
              <span className="management-icon"><FolderOpen size={20}/></span>
              <div>
                <h3 id="project-management-title">Manage this project</h3>
                <p>Update files, change its name, clear previous results, or remove it. These actions are optional.</p>
              </div>
            </div>
            <input ref={updateRef} className="screen-reader" type="file" accept=".zip,.py" multiple aria-label="Select files to add or replace" onChange={(event: ChangeEvent<HTMLInputElement>) => void mergeFiles(event)}/>
            <div className="option-actions management-common-actions">
              <button type="button" className="btn btn-outline" disabled={running || managing} onClick={() => updateRef.current?.click()}><Plus size={16}/> Add / replace files</button>
              <button type="button" className="btn btn-quiet" disabled={running || managing} onClick={() => void changeProject('rename')}>Rename project</button>
            </div>
            <div className="option-actions management-maintenance-actions">
              <button type="button" className="btn btn-quiet" disabled={running || managing} onClick={() => void changeProject('clear')}><RefreshCw size={15}/> Clear old results</button>
              <button type="button" className="btn btn-danger" disabled={running || managing} onClick={() => void changeProject('delete')}><Trash2 size={15}/> Delete project</button>
            </div>
            <details className="nested-details management-file-list"><summary><FolderOpen size={15}/> View & manage project files ({files.length}) <ChevronDown size={15} className="files-chevron"/></summary>
              {files.length ? <ul className="file-management">{files.map(item => <li key={item.path}><span>{item.path}</span><button type="button" className="file-delete" disabled={running || managing} onClick={() => void removeFile(item.path)} aria-label={`Remove ${item.path}`}><Trash2 size={15}/> Remove</button></li>)}</ul> : <p>No files are available.</p>}
            </details>
            <p className="management-safety-note">Clearing results keeps your files. Deleting the project permanently removes its saved files and results.</p>
          </section>}
        </>}
      </section>

      <section className="surface action-surface" aria-labelledby="start-heading">
        <div className="section-head"><div><div className="section-eyebrow">STEP 2</div><h2 id="start-heading">Run your checks</h2><p>Code issues, automated tests, coverage, and test effectiveness — together.</p></div><div className="step-circle">02</div></div>
        <button type="button" className="btn btn-main" disabled={!selected || running || uploading || managing || loadingProject || booting} onClick={startAnalysis}>
          {running ? <LoaderCircle className="spin" size={22}/> : <Play size={21} fill="currentColor"/>}
          {running ? 'Full analysis in progress…' : 'Run Full Analysis'}
          {!running && <ArrowRight size={20}/>}
        </button>
        <div className="action-note"><ShieldCheck size={16}/>{!selected ? 'Upload a project to enable analysis.' : running ? 'Checks are performed using the real local CATCH engine and Docker.' : 'One click runs every applicable check. Your uploaded files will not be changed.'}</div>
        {running && <div className="stop-area"><button type="button" className="btn btn-stop" onClick={() => void stopAfterCurrent()} disabled={!!currentFlow?.stopRequested}><Square size={15}/> {currentFlow?.stopRequested ? 'Stop requested' : 'Stop after current check'}</button><span>Running Docker checks finish safely before stopping.</span></div>}
      </section>

      {(running || done) && currentFlow && <section className="surface progress-surface" aria-labelledby="progress-title"><div className="section-head"><div><div className="section-eyebrow">ANALYSIS STATUS</div><h2 id="progress-title">{running ? 'Checking your code' : 'What CATCH checked'}</h2><p>Every stage reports its real status. Skipped checks are not counted as passes.</p></div>{running && <LoaderCircle size={23} className="spin yellow"/>}</div>
        <div className="stage-list" aria-live="polite">{STEPS.map(({ key, title, description }) => {
          const step = currentFlow.steps[key]
          return <div key={key} className={`stage stage-${step.status}`}><span className={`stage-symbol state-${step.status}`}><StateSymbol state={step.status}/></span><div className="stage-description"><strong>{title}</strong><small>{step.detail || description}</small></div><span className={`state-label state-label-${step.status}`}>{step.status === 'running' ? 'Running' : step.status === 'waiting' ? 'Waiting' : step.status === 'completed' ? 'Done' : step.status === 'skipped' ? 'Skipped' : 'Needs attention'}</span></div>
        })}</div></section>}

      {showResults && selected && <section className="surface results-surface" aria-labelledby="results-title"><div className="section-head results-heading"><div><div className="section-eyebrow">STEP 3</div><h2 id="results-title">Your results</h2><p>{done ? statusText : 'Latest saved checks for this project. They may have been run at different times.'}</p></div><div className="step-circle">03</div></div>
        <div className="metrics"><MiniMetric label="Code issues" value={results.analysis ? problems.length : '—'} tone={problems.length ? 'bad' : results.analysis ? 'good' : undefined} hint={results.analysis ? `${analyzedFiles} Python files checked` : 'No code report'}/>
          <MiniMetric label="Tests passed" value={testStatusAvailable && testReport ? passes : '—'} tone={passes && failures === 0 ? 'good' : undefined} hint={testStatusAvailable ? `${failures} failed` : 'Not yet available'}/>
          <MiniMetric label="Code tested" value={coveragePercent === null ? '—' : `${coveragePercent.toFixed(1)}%`} hint="Line coverage"/>
          <MiniMetric label="Test effectiveness" value={mutationScore === null ? '—' : `${mutationScore.toFixed(1)}%`} hint="Mutation score"/>
        </div>
        <div className="report-actions"><button type="button" className="btn btn-outline" onClick={downloadReport}><Download size={17}/> Download report <span className="report-type">HTML</span></button></div>
        {testHasError && results.pytest && <div className="failure-focus" aria-label="Test failures and execution logs">
          <div className="failure-focus-heading"><div><span className="failure-focus-eyebrow"><XCircle size={17}/> TEST FAILURE DETAILS</span><h3>{failedCases.length || failures || 1} failure{(failedCases.length || failures) === 1 ? '' : 's'} detected</h3><p>Read exactly where testing failed. Logs are visible below; local AI can explain the error and suggest a fix.</p></div></div>
          {failedCases.length > 0 ? <div className="failure-cards">{failedCases.slice(0, 40).map((test, index) => {
            const location = test.message?.match(/([\w./-]+\.py):(\d+)/)
            return <div className="failure-card" key={`${test.nodeid}-${index}`}>
              <div className="failure-card-heading"><XCircle size={17}/><strong>{test.nodeid}</strong></div>
              <div className="failure-location">{location ? `Location: ${location[1]} · line ${location[2]}` : `Test file: ${test.nodeid.split('::')[0]}`}</div>
              <pre className="failure-traceback">{test.message || 'Pytest reported this failure without an assertion message.'}</pre>
              <button type="button" className="btn btn-explain" disabled={chatBusy || chatStatus !== 'ready' || running} onClick={() => void explainFailure(test.nodeid)}><Sparkles size={16}/> Explain Error &amp; Suggest Fix</button>
            </div>
          })}</div> : <p className="failure-empty">Pytest could not complete normally. Read the execution error and logs below to find the cause.</p>}
          {failedCases.length > 40 && <p className="failure-empty">Showing the first 40 failures. The full report is available in the exported JSON.</p>}
          {!failedCases.length && <button type="button" className="btn btn-explain" disabled={chatBusy || chatStatus !== 'ready' || running} onClick={() => void explainFailure()}><Sparkles size={16}/> Explain Error &amp; Suggest Fix</button>}
          <div className="failure-log-head"><div><strong><FileCode2 size={17}/> Technical execution logs</strong><span>Full captured output · scroll to inspect</span></div><button type="button" className="btn btn-quiet" onClick={() => { void navigator.clipboard.writeText(executionLogs).then(() => setNotice('Execution logs copied to clipboard.')).catch(() => setError('Could not copy logs automatically. Select the log text to copy it.')) }}><Copy size={15}/> Copy Logs</button></div>
          <pre className="terminal failure-full-log" tabIndex={0}>{executionLogs || 'No execution output was captured.'}</pre>
          <p className="failure-ai-hint">{chatStatus === 'ready' ? 'Click an AI button to send this specific failure and bounded, relevant project code to GPT-OSS running locally. CATCH will not change your files.' : 'CATCH AI is offline. Logs and test details remain available; start Ollama with gpt-oss:20b to enable explanations.'}</p>
        </div>}
        <details className="breakdown" open={anyCheckFailures}><summary><span><FileCode2 size={17}/> See detailed results</span><ChevronDown size={17}/></summary>
          <div className="breakdown-body">
            <h3>Code checks</h3><p>{results.analysis ? `${analyzedFiles} files inspected; ${diagnostics.length} findings.` : 'No code-check report is available.'}</p>
            {!!diagnostics.length && <ul className="details-list">{diagnostics.slice(0, 100).map((item, index) => <li key={index}><span className="detail-title">{item.code ?? item.rule ?? 'Finding'}</span><span>{item.message ?? item.description ?? ''} {item.path ?? item.file ?? ''}{item.line ? `:${item.line}` : ''}</span></li>)}</ul>}
            <h3>Automated tests</h3>{results.pytest ? <><p>{results.pytest.error || testReport?.error || `${passes} passed, ${failures} failed. ${formatSeconds(testReport?.execution?.duration_seconds ?? results.pytest.duration_seconds)}.`}</p>
              {!!testCases.length && <ul className="details-list">{testCases.slice(0, 200).map((test, index) => <li key={index}><span className="detail-title">{test.outcome === 'passed' ? '✓' : '!' } {test.nodeid}</span><span>{test.message || test.outcome}</span></li>)}</ul>}
              {testReport?.execution && !testHasError && <details className="nested-details"><summary><FileCode2 size={16}/> View technical execution logs <ChevronDown size={15}/></summary><p>Standard output</p><pre className="terminal">{testReport.execution.stdout || 'No output.'}</pre><p>Standard error</p><pre className="terminal">{testReport.execution.stderr || 'No output.'}</pre></details>}
            </> : <p>No automated test results are available.</p>}
            <h3>Code tested (coverage)</h3><p>{coverageReport?.error || (coveragePercent === null ? 'No coverage percentage available.' : `${coveragePercent.toFixed(1)}% of measurable production lines were covered.`)}</p>
            {!!coverageReport?.files?.length && <ul className="details-list">{coverageReport.files.map(item => <li key={item.path}><span className="detail-title">{item.path}</span><span>{safeNumber(item.percent) === null ? 'Not measurable' : `${item.percent!.toFixed(1)}%`} · {(item.missing_lines ?? []).length} uncovered lines</span></li>)}</ul>}
            <h3>Test effectiveness (mutations)</h3><p>{mutationReport?.error || (mutationScore === null ? 'No mutation score available.' : `${mutationScore.toFixed(1)}% of valid mutations were detected by your tests.`)}</p>
            {!!mutationReport?.results?.length && <ul className="details-list">{mutationReport.results.slice(0, 120).map(item => <li key={item.id}><span className="detail-title">{item.file}:{item.line} — {item.operator}</span><span>{item.status}</span></li>)}</ul>}
            <details className="nested-details export-details"><summary>Original machine-readable reports</summary><div className="export-list">
              {results.analysis && <a href={`/api/reports/${encodeURIComponent(selected.project_id)}`} download="catch-analysis.json">Code checks · JSON</a>}
              {results.pytest?.report && <><a href={`/api/jobs/${encodeURIComponent(results.pytest.job_id)}/report`} download="catch-tests.json">Automated tests · JSON</a><a href={`/api/jobs/${encodeURIComponent(results.pytest.job_id)}/report.csv`} download="catch-tests.csv">Automated tests · CSV</a><a href={`/api/jobs/${encodeURIComponent(results.pytest.job_id)}/junit.xml`} download="catch-tests.xml">JUnit XML</a></>}
              {results.coverage?.report && <a href={`/api/jobs/${encodeURIComponent(results.coverage.job_id)}/report`} download="catch-coverage.json">Coverage · JSON</a>}
              {results.mutation?.report && <a href={`/api/jobs/${encodeURIComponent(results.mutation.job_id)}/report`} download="catch-mutation.json">Mutations · JSON</a>}
            </div></details>
          </div>
        </details>
        {failures > 0 && results.pytest && <details className="ai-details"><summary><Sparkles size={17}/> Optional: explain failed tests with local AI <ChevronDown size={16}/></summary>
          <div className="ai-inner"><p>Sends a limited set of failure messages to your local Ollama service only if you approve. No source code is sent. Suggestions may be inaccurate.</p>
            <label className="checkbox-label"><input type="checkbox" checked={aiConsent} onChange={(event: ChangeEvent<HTMLInputElement>) => setAiConsent(event.target.checked)}/> I consent to sharing these failure messages with my local Ollama model.</label>
            <label className="field-label">Local Ollama model <input className="text-input" value={aiModel} onChange={(event: ChangeEvent<HTMLInputElement>) => setAiModel(event.target.value)} /></label>
            <button type="button" className="btn btn-quiet" disabled={!aiConsent || aiLoading} onClick={() => void askAI()}>{aiLoading ? <LoaderCircle size={16} className="spin"/> : <Sparkles size={16}/>} {aiLoading ? 'Asking local AI…' : 'Explain failures'}</button>
            {aiContent && <div className="ai-output">{(['observations', 'hypotheses', 'recommendations'] as const).map(key => <div key={key}><strong>{key}</strong><ul>{(Array.isArray(isRecord(aiContent.content) ? aiContent.content[key] : undefined) ? (aiContent.content as Record<string, string[]>)[key] : []).map((value: string, i: number) => <li key={i}>{value}</li>)}</ul></div>)}<small>Unverified suggestions. No code changes were made.</small></div>}
          </div>
        </details>}
      </section>}

      {selected && !running && showResults && <section className="restart-panel" aria-labelledby="start-over-heading">
        <div className="restart-copy">
          <h2 id="start-over-heading">Want to check another project?</h2>
          <p>Start a fresh analysis with different files. Your saved projects and previous results will stay available.</p>
        </div>
        <button type="button" className="btn btn-restart" disabled={uploading || managing || loadingProject || booting} onClick={startOver}>
          <RefreshCw size={17}/> Start over · upload new files
        </button>
      </section>}

      <section className="catch-ai-chat" aria-labelledby="catch-ai-chat-heading">
        <div className="catch-ai-chat-header">
          <div><h2 id="catch-ai-chat-heading"><Sparkles size={19}/> CATCH AI Assistant</h2><p>Ask Python questions with local GPT-OSS 20B. When you use Explain Error &amp; Suggest Fix, CATCH supplies the selected test report and bounded source excerpts. No files are modified.</p></div>
          <span className={`catch-ai-status ${chatStatus}`}>{chatStatus === 'ready' ? '● AI Ready' : chatStatus === 'checking' ? 'Checking AI…' : '○ AI Offline'}</span>
        </div>
        {chatContext && <div className="catch-ai-linked"><FileCode2 size={16}/> Discussing {chatContext.testNodeid || 'failed tests'} · Run {chatContext.jobId.slice(0, 8)} · Follow-up questions use the same failure context.</div>}
        {chatStatus !== 'ready' && <div className="catch-ai-notice">{chatStatus === 'checking' ? 'Checking your local Ollama installation…' : 'Start Ollama and make sure gpt-oss:20b is installed.'} <button type="button" className="btn btn-quiet" onClick={() => void refreshAI()}>Reconnect</button></div>}
        <div className="catch-ai-messages" role="log" aria-live="polite">
          {chatMessages.length === 0 && <div className="catch-ai-welcome">Hello! I’m CATCH AI. Ask me about Python, pytest, debugging, or how to improve your tests.</div>}
          {chatMessages.map((item, index) => <div key={index} className={`catch-ai-bubble ${item.role}`}><strong>{item.role === 'user' ? 'You' : 'CATCH AI'}</strong><div>{item.content}</div></div>)}
          {chatBusy && <div className="catch-ai-welcome"><LoaderCircle size={15} className="spin"/> GPT-OSS is thinking…</div>}
        </div>
        {chatError && <p className="catch-ai-error" role="alert">{chatError}</p>}
        <form className="catch-ai-compose" onSubmit={event => { event.preventDefault(); void sendChat() }}>
          <input className="text-input" aria-label="Message CATCH AI" placeholder="Ask CATCH AI about Python or your tests…" value={chatInput} maxLength={8000} onChange={event => setChatInput(event.target.value)} disabled={chatStatus !== 'ready' || chatBusy}/>
          <button type="submit" className="btn btn-primary" disabled={chatStatus !== 'ready' || chatBusy || !chatInput.trim()}>{chatBusy ? 'Thinking…' : 'Send'} <ArrowRight size={16}/></button>
        </form>
      </section>

      {!selected && !booting && <div className="onboarding"><div className="onboarding-title"><Gauge size={20}/> How CATCH works</div><div className="onboarding-steps"><div><strong>1. Add your project</strong><span>Upload a ZIP or Python files.</span></div><div><strong>2. Run full analysis</strong><span>One action starts all supported checks.</span></div><div><strong>3. Understand the results</strong><span>Review findings and download a report.</span></div></div></div>}
    </main><footer className="site-footer"><span>CATCH · Your local Python testing workspace</span><span>Actual checks. Understandable results.</span></footer>
  </div>
}

export default App
