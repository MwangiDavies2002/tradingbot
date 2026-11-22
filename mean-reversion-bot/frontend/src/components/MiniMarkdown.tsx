/**
 * components/MiniMarkdown.tsx
 * ─────────────────────────────────────────────────────────────────────────────
 * Tiny dependency-free markdown renderer for research reports.
 * Supports: headings, tables, bullet/numbered lists, blockquotes, **bold**,
 * `inline code`, code blocks, horizontal rules, links and paragraphs —
 * enough to render the ORB research reports readably.
 * ─────────────────────────────────────────────────────────────────────────────
 */
import React from 'react'

function inline(text: string): React.ReactNode[] {
  // bold + inline code, processed left-to-right
  const out: React.ReactNode[] = []
  const re = /(\*\*[^*]+\*\*|`[^`]+`)/g
  let last = 0, m: RegExpExecArray | null, key = 0
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const tok = m[0]
    if (tok.startsWith('**')) out.push(<strong key={key++} className="text-slate-100">{tok.slice(2, -2)}</strong>)
    else out.push(<code key={key++} className="bg-slate-800 text-cyan-300 rounded px-1 py-0.5 text-[0.85em]">{tok.slice(1, -1)}</code>)
    last = m.index + tok.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

function renderLine(text: string, key: number): React.ReactNode {
  if (text.startsWith('#')) {
    const level = text.match(/^#+/)?.[0].length ?? 1
    const body = text.replace(/^#+\s*/, '')
    const cls = ['text-xl font-bold text-white mt-5 mb-2', 'text-lg font-bold text-cyan-300 mt-4 mb-2',
      'text-base font-semibold text-slate-200 mt-3 mb-1.5'][Math.min(2, level - 1)]
    return <div key={key} className={cls}>{inline(body)}</div>
  }
  return <p key={key} className="text-slate-300 text-sm leading-relaxed my-1.5">{inline(text)}</p>
}

export default function MiniMarkdown({ markdown }: { markdown: string }) {
  const lines = (markdown || '').split('\n')
  const blocks: React.ReactNode[] = []
  let i = 0, key = 0

  while (i < lines.length) {
    const line = lines[i].trimEnd()
    if (!line.trim()) { i++; continue }

    if (line.trim() === '---' || line.trim() === '***') {
      blocks.push(<hr key={key++} className="border-slate-700 my-4" />); i++; continue
    }

    // table
    if (line.trim().startsWith('|') && i + 1 < lines.length && /^\s*\|[\s:|-]+\|?\s*$/.test(lines[i + 1])) {
      const parseRow = (l: string) => l.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim())
      const header = parseRow(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && lines[i].trim().startsWith('|')) { rows.push(parseRow(lines[i])); i++ }
      blocks.push(
        <div key={key++} className="overflow-x-auto my-3">
          <table className="w-full text-xs text-left border border-slate-700 rounded">
            <thead>
              <tr className="bg-slate-800/80">
                {header.map((h, hi) => <th key={hi} className="px-2.5 py-2 border-b border-slate-700 text-slate-300 font-semibold">{inline(h)}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri} className="border-b border-slate-800 last:border-0">
                  {r.map((c, ci) => <td key={ci} className="px-2.5 py-1.5 text-slate-300">{inline(c)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>)
      continue
    }

    // code block
    if (line.trim().startsWith('```')) {
      const buf: string[] = []; i++
      while (i < lines.length && !lines[i].trim().startsWith('```')) { buf.push(lines[i]); i++ }
      i++
      blocks.push(<pre key={key++} className="bg-slate-900 border border-slate-700 rounded-lg p-3 my-3 overflow-x-auto"><code className="text-xs text-slate-300">{buf.join('\n')}</code></pre>)
      continue
    }

    // blockquote
    if (line.trim().startsWith('>')) {
      const buf: string[] = []
      while (i < lines.length && lines[i].trim().startsWith('>')) { buf.push(lines[i].replace(/^\s*>\s?/, '')); i++ }
      blocks.push(<blockquote key={key++} className="border-l-2 border-cyan-700 pl-3 my-2 text-slate-400 text-sm">{inline(buf.join(' '))}</blockquote>)
      continue
    }

    // bullet / numbered lists
    if (/^\s*([-*]|\d+\.)\s/.test(line)) {
      const ordered = /^\s*\d+\./.test(line)
      const items: string[] = []
      while (i < lines.length && /^\s*([-*]|\d+\.)\s/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*([-*]|\d+\.)\s+/, '')); i++
      }
      blocks.push(ordered
        ? <ol key={key++} className="list-decimal list-inside my-2 space-y-1 text-sm text-slate-300 pl-2">{items.map((it, ii) => <li key={ii}>{inline(it)}</li>)}</ol>
        : <ul key={key++} className="list-disc list-inside my-2 space-y-1 text-sm text-slate-300 pl-2">{items.map((it, ii) => <li key={ii}>{inline(it)}</li>)}</ul>)
      continue
    }

    blocks.push(renderLine(line, key++))
    i++
  }

  return <div>{blocks}</div>
}
