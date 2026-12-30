import { isValidElement, useState, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import { Highlight, themes, type Language } from 'prism-react-renderer'
import { Check, Copy, ExternalLink } from 'lucide-react'
import { normalizeModelMarkdown } from './markdownNormalization'
import 'katex/dist/katex.min.css'

const allowedLanguages = new Set([
  'python', 'javascript', 'typescript', 'jsx', 'tsx', 'java', 'go', 'rust', 'json',
  'css', 'html', 'markup', 'bash', 'shell', 'sql', 'yaml', 'markdown', 'diff',
  'powershell', 'c', 'cpp', 'csharp', 'php', 'ruby', 'swift', 'kotlin',
])
const aliases: Record<string, string> = {
  js: 'javascript', ts: 'typescript', py: 'python', sh: 'bash', shell: 'bash',
  xml: 'markup', html: 'markup', yml: 'yaml', ps1: 'powershell', cs: 'csharp',
}
const safeUrl = (url: string) => /^(https?:\/\/|mailto:)/i.test(url.trim()) ? url : ''

function CodeBlock({ code, language }: { code: string; language: string }) {
  const [copied, setCopied] = useState(false)
  const resolved = aliases[language.toLowerCase()] || language.toLowerCase()
  const lang = allowedLanguages.has(resolved) ? resolved as Language : 'markup'
  async function copyCode() {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1800)
    } catch { setCopied(false) }
  }
  if (code.length > 60000 || code.split('\n').length > 1000) {
    return <div className="rich-code-block"><div className="rich-code-header"><span>{language || 'text'} · plain text for performance</span><button type="button" onClick={() => void copyCode()}><Copy size={14}/> Copy code</button></div><pre className="rich-code-pre" tabIndex={0}>{code}</pre></div>
  }
  return <div className="rich-code-block">
    <div className="rich-code-header"><span>{language || 'text'}</span><button type="button" onClick={() => void copyCode()} aria-label="Copy code block">{copied ? <Check size={14}/> : <Copy size={14}/>} {copied ? 'Copied' : 'Copy code'}</button></div>
    <Highlight code={code} language={lang} theme={themes.vsDark}>
      {({ className, tokens, getLineProps, getTokenProps }) => <pre className={`rich-code-pre ${className}`} tabIndex={0}>
        {tokens.map((line, i) => <div {...getLineProps({ line, key: i })} key={i} className="rich-code-line">
          {line.map((token, j) => <span {...getTokenProps({ token, key: j })} key={j}/>)}
        </div>)}
      </pre>}
    </Highlight>
  </div>
}

function extractCode(children: ReactNode): { code: string; language: string } | null {
  const item = Array.isArray(children) ? children[0] : children
  if (!isValidElement<{ className?: string; children?: ReactNode }>(item)) return null
  const value = item.props.children
  if (typeof value !== 'string' && typeof value !== 'number') return null
  const language = /(?:^|\s)language-([a-zA-Z0-9+#-]+)/.exec(item.props.className || '')?.[1] || ''
  return { code: String(value).replace(/\n$/, ''), language }
}

/** Render model text as structured, safely escaped Markdown, never executable HTML. */
export default function RichMessage({ content }: { content: string }) {
  return <div className="rich-markdown">
    <ReactMarkdown
      remarkPlugins={[remarkGfm, remarkMath]}
      rehypePlugins={[[rehypeKatex, { strict: 'ignore', trust: false, throwOnError: false }]]}
      skipHtml
      urlTransform={safeUrl}
      components={{
        a: ({ href, children }) => href && safeUrl(href) ? <a href={href} target="_blank" rel="noopener noreferrer">{children}<ExternalLink size={12} aria-hidden="true"/></a> : <span>{children}</span>,
        pre: ({ children }) => {
          const extracted = extractCode(children)
          return extracted ? <CodeBlock {...extracted}/> : <pre className="rich-code-pre">{children}</pre>
        },
        code: ({ children, className }) => <code className={className}>{children}</code>,
        table: ({ children }) => <div className="rich-table-scroll" role="region" aria-label="Scrollable table" tabIndex={0}><table>{children}</table></div>,
      }}
    >{normalizeModelMarkdown(content)}</ReactMarkdown>
  </div>
}
