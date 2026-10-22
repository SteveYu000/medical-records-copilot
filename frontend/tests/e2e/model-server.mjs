// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Responses protocol fixture for UI lifecycle tests only. Never measures model quality.
import { createServer } from 'node:http'

const port = Number(process.env.E2E_MODEL_PORT ?? '8039')
createServer(async (request, response) => {
  if (request.url === '/health') { response.end('ok'); return }
  if (request.method !== 'POST' || request.url !== '/responses') {
    response.writeHead(404); response.end(); return
  }
  const chunks = []
  for await (const chunk of request) chunks.push(chunk)
  const payload = JSON.parse(Buffer.concat(chunks).toString())
  let context
  try { context = JSON.parse(payload.input[0].content[0].text) } catch { context = {} }
  const source = context.sources?.find(item => item.text.includes('神志清楚'))
  let answer
  if (payload.text?.format?.name === 'document_wording_proposals') {
    answer = { edits: [] }
  } else if (payload.text?.format?.name === 'document_wording_review') {
    answer = { decisions: [] }
  } else if (context.clauses) {
    answer = { facts: context.clauses.map(clause => {
      const plan = /拟|计划|建议/.test(clause.text)
      return { id: clause.id, section: plan ? 'plan' : /神志|意识|瞳孔|肌力|查体/.test(clause.text) ? 'objective'
        : /既往/.test(clause.text) ? 'history' : /考虑|诊断/.test(clause.text) ? 'assessment' : 'subjective',
        subject: 'patient', temporal: plan ? 'future' : /既往/.test(clause.text) ? 'history' : 'current',
        polarity: /否认|未见/.test(clause.text) ? 'negative' : 'unknown', certainty: /考虑|疑似/.test(clause.text) ? 'suspected' : 'certain',
        event_state: plan ? 'planned' : 'observed' }
    }) }
  } else if (!context.mode) {
    answer = {}
  } else if (context.mode === 'verify') {
    answer = { supported: Boolean(source), evidence: source ? [{ source_id: source.id, quote: source.text }] : [] }
  } else if (context.mode === 'candidates') {
    const tail = context.prefix.endsWith('神智') ? '神智' : context.prefix === '神' ? '神' : null
    answer = { candidates: tail ? ['神志清楚', '神志不清'].map(text => ({ text, replace_tail: tail, source_ids: [] })) : [] }
  } else {
    answer = { text: context.prefix === '查体：' && source ? '神志清楚。' : '', source_ids: [] }
    if (answer.text) answer.source_ids.push(source.id)
  }
  const text = JSON.stringify(answer)
  response.writeHead(200, { 'Content-Type': 'text/event-stream' })
  response.write(`data: ${JSON.stringify({ type: 'response.output_text.delta', delta: text })}\n\n`)
  response.end(`data: ${JSON.stringify({ type: 'response.completed', response: { status: 'completed', output: [
    { type: 'message', role: 'assistant', content: [{ type: 'output_text', text }] },
  ] } })}\n\n`)
}).listen(port, '127.0.0.1')
