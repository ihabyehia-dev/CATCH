/**
 * Lightly repair common Ollama output conventions for markdown renderers.
 * The caller must render with a safe Markdown renderer (raw HTML disabled).
 * Fenced and inline code are never rewritten.
 */
function normalizePlainText(part: string): string {
  return part
    .split(/(`[^`\n]*`)/g)
    .map(piece => {
      if (piece.startsWith('`')) return piece
      const lines = piece.split('\n').map(line =>
        /^\s*\|.*\|\s*$/.test(line)
          ? line.replace(/<br\s*\/?\s*>/gi, ' · ')
          : line.replace(/<br\s*\/?\s*>/gi, '\n'),
      )
      return lines.join('\n')
        .replace(/\\\[\s*([\s\S]*?)\s*\\\]/g, (_whole, expression: string) => `\n$$\n${expression.trim()}\n$$\n`)
        .replace(/\\\(([^\n]*?)\\\)/g, (_whole, expression: string) => `$${expression.trim()}$`)
        // '$50 and $20' are prices, not math. Dollar-delimited expressions stay intact.
        .replace(/(^|[^\w\\])\$(\d[\d,]*(?:\.\d{1,2})?)(?=\s|[,;.!?:)]|$)/gm,
          (_whole, prefix: string, amount: string) => `${prefix}\\$${amount}`)
    })
    .join('')
}

export function normalizeModelMarkdown(raw: string): string {
  const lines = raw.replace(/\r\n?/g, '\n').split('\n')
  const chunks: string[] = []
  let outside: string[] = []
  let inFence = false
  let fenceChar = ''
  let fenceLength = 0
  const flush = () => { if (outside.length) { chunks.push(normalizePlainText(outside.join('\n'))); outside = [] } }
  for (const line of lines) {
    const opening = /^ {0,3}(`{3,}|~{3,})/.exec(line)
    if (!inFence && opening) {
      flush()
      inFence = true
      fenceChar = opening[1][0]
      fenceLength = opening[1].length
      chunks.push(line)
    } else if (inFence) {
      chunks.push(line)
      const closing = /^ {0,3}(`{3,}|~{3,})\s*$/.exec(line)
      if (closing && closing[1][0] === fenceChar && closing[1].length >= fenceLength) inFence = false
    } else outside.push(line)
  }
  flush()
  // Chunks are separated only by logical boundaries; the output's original newlines persist.
  return chunks.join('\n')
}
