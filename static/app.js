let bearerToken = '';

function authHeaders(extra = {}) {
  const h = {...extra};
  if (bearerToken) h['Authorization'] = `Bearer ${bearerToken}`;
  return h;
}

function connectToken() {
  bearerToken = document.getElementById('tokenInput').value.trim();
  loadMe();
}

function switchPage(p) {
  document.getElementById('pageAgent').classList.toggle('active', p === 'agent');
  document.getElementById('pageAudit').classList.toggle('active', p === 'audit');
  document.getElementById('tabAgent').classList.toggle('active', p === 'agent');
  document.getElementById('tabAudit').classList.toggle('active', p === 'audit');
  if (p === 'audit') loadAudits();
}

async function loadMe() {
  const statusEl = document.getElementById('authStatus');
  if (!bearerToken) {
    statusEl.textContent = 'Enter a Bearer token to connect.';
    statusEl.style.color = '#fca5a5';
    return;
  }
  const res = await fetch('/api/me', {headers: authHeaders()});
  if (!res.ok) {
    statusEl.textContent = `Authentication failed (${res.status}).`;
    statusEl.style.color = '#fca5a5';
    return;
  }
  const t = await res.json();
  statusEl.textContent = `Connected as ${t.subject}`;
  statusEl.style.color = '#86efac';
  document.getElementById('tenantName').textContent = t.display_name;
  document.getElementById('tenantDesc').textContent = t.description;

  const tblEl = document.getElementById('allowedTables');
  tblEl.textContent = '';
  const entries = Object.entries(t.live_schema || {});
  if (!entries.length) {
    const em = document.createElement('em');
    em.textContent = 'None';
    tblEl.appendChild(em);
  } else {
    for (const [tbl, cols] of entries) {
      const row = document.createElement('div');
      const code = document.createElement('code');
      code.textContent = tbl;
      row.appendChild(code);
      row.appendChild(document.createTextNode(` (${cols.join(', ')})`));
      tblEl.appendChild(row);
    }
  }

  const ffEl = document.getElementById('forcedFilters');
  ffEl.textContent = '';
  const ffCode = document.createElement('code');
  ffCode.textContent = JSON.stringify(t.forced_filters || {});
  ffEl.appendChild(ffCode);
}

function setQ(q) { document.getElementById('qInput').value = q; }

async function askAgent() {
  const question = document.getElementById('qInput').value.trim();
  if (!question) return;
  if (!bearerToken) {
    document.getElementById('answerBox').textContent = 'Please enter your Bearer token and click Connect first.';
    return;
  }
  const btn = document.getElementById('askBtn');
  btn.disabled = true;
  const traceEl = document.getElementById('traceLogs');
  traceEl.textContent = '';
  document.getElementById('answerBox').textContent = 'Thinking...';
  const sqlEl = document.getElementById('sqlBox');
  sqlEl.textContent = '';

  const resp = await fetch('/api/chat/stream', {
    method: 'POST',
    headers: authHeaders({'Content-Type': 'application/json'}),
    body: JSON.stringify({question})
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({detail: resp.statusText}));
    document.getElementById('answerBox').textContent = `Error (${resp.status}): ${err.detail || 'Request failed'}`;
    btn.disabled = false;
    return;
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  while (true) {
    const {done, value} = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, {stream: true}).replace(/\r\n/g, '\n');
    const parts = buffer.split('\n\n');
    buffer = parts.pop();
    for (const block of parts) {
      let ev = 'message', dataStr = '';
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) ev = line.slice(6).trim();
        if (line.startsWith('data:')) dataStr += line.slice(5).trim();
      }
      if (!dataStr) continue;
      const d = JSON.parse(dataStr);
      if (ev === 'progress') {
        const lineDiv = document.createElement('div');
        if (d.stage === 'telemetry' && d.telemetry) {
          const t = d.telemetry;
          lineDiv.style.color = '#94a3b8';
          lineDiv.textContent = `[telemetry:${t.stage}] ${t.provider}:${t.model} | ${(t.duration_ms/1000).toFixed(2)}s | ${t.input_tokens}+${t.output_tokens} tok`;
        } else {
          lineDiv.textContent = `[${d.stage}] ${d.message}`;
        }
        traceEl.appendChild(lineDiv);
      }
      if (ev === 'complete') {
        document.getElementById('answerBox').textContent = d.answer;
        sqlEl.textContent = '';
        if (d.safe_sql) {
          const strong = document.createElement('strong');
          strong.textContent = 'Enforced Safe SQL: ';
          const code = document.createElement('code');
          code.textContent = d.safe_sql;
          sqlEl.appendChild(strong);
          sqlEl.appendChild(code);
        } else {
          const span = document.createElement('span');
          span.className = 'badge err';
          span.textContent = d.status;
          sqlEl.appendChild(span);
          sqlEl.appendChild(document.createTextNode(` ${d.guardrail_reason || ''}`));
        }
      }
      if (ev === 'error') {
        document.getElementById('answerBox').textContent = 'Error: ' + d.error;
      }
    }
  }
  btn.disabled = false;
}

async function inspectAudit(queryId) {
  if (!bearerToken) return;
  const res = await fetch(`/api/audits/${encodeURIComponent(queryId)}/telemetry`, {headers: authHeaders()});
  if (!res.ok) return;
  const d = await res.json();
  const events = d.events || [];
  const totalMs = events.reduce((a, e) => a + Number(e.duration_ms || 0), 0);
  const totalTokens = events.reduce((a, e) => a + Number(e.input_tokens || 0) + Number(e.output_tokens || 0), 0);
  const gemCost = events.filter((e) => e.provider === 'gemini').reduce((a, e) => a + Number(e.estimated_cost_usd || 0), 0);
  const groqCost = events.filter((e) => e.provider === 'groq').reduce((a, e) => a + Number(e.estimated_cost_usd || 0), 0);
  document.getElementById('auditTelQid').textContent = `${queryId} — Duration: ${(totalMs / 1000).toFixed(2)}s | Tokens: ${totalTokens} | Gemini: $${gemCost.toFixed(5)} | Groq: $${groqCost.toFixed(5)}`;
  document.getElementById('auditTelemetryPanel').style.display = 'block';
  const tb = document.getElementById('auditTelemetryBody');
  tb.textContent = '';
  for (const e of events) {
    const tr = document.createElement('tr');
    const c1 = document.createElement('td'); const k1 = document.createElement('code'); k1.textContent = e.stage || ''; c1.appendChild(k1); tr.appendChild(c1);
    const c2 = document.createElement('td'); c2.textContent = [e.provider, e.model].filter(Boolean).join(': ') || '-'; tr.appendChild(c2);
    const c3 = document.createElement('td'); c3.textContent = `${Number(e.duration_ms || 0).toFixed(1)} ms`; tr.appendChild(c3);
    const c4 = document.createElement('td'); c4.textContent = `${e.input_tokens || 0} / ${e.output_tokens || 0}`; tr.appendChild(c4);
    const c6 = document.createElement('td'); c6.textContent = `$${Number(e.estimated_cost_usd || 0).toFixed(6)}`; tr.appendChild(c6);
    const c7 = document.createElement('td'); c7.textContent = e.detail || '-'; tr.appendChild(c7);
    tb.appendChild(tr);
  }
}

async function loadAudits() {
  const tbody = document.getElementById('auditBody');
  tbody.textContent = '';
  if (!bearerToken) return;
  const res = await fetch('/api/audits', {headers: authHeaders()});
  if (!res.ok) return;
  const d = await res.json();
  for (const a of (d.audits || [])) {
    const tr = document.createElement('tr');
    const c0 = document.createElement('td');
    c0.textContent = a.created_at ? new Date(a.created_at).toLocaleTimeString() : '-';
    tr.appendChild(c0);
    const c1 = document.createElement('td'); const code1 = document.createElement('code'); code1.textContent = a.tenant_id; c1.appendChild(code1); tr.appendChild(c1);
    const c2 = document.createElement('td'); c2.textContent = a.question; tr.appendChild(c2);
    const c3 = document.createElement('td'); const b = document.createElement('span'); b.className = `badge ${a.status === 'executed' ? 'ok' : 'err'}`; b.textContent = a.status; c3.appendChild(b); tr.appendChild(c3);
    const c4 = document.createElement('td'); c4.textContent = String(a.row_count); tr.appendChild(c4);
    const c5 = document.createElement('td'); c5.textContent = `${((a.duration_ms || 0)/1000).toFixed(2)}s`; tr.appendChild(c5);
    const c6 = document.createElement('td'); c6.textContent = String(a.total_tokens || 0); tr.appendChild(c6);
    const cm = document.createElement('td');
    cm.textContent = a.model_used ? `${a.model_used} (${((a.llm_duration_ms || 0)/1000).toFixed(2)}s)` : '-';
    tr.appendChild(cm);
    const c7 = document.createElement('td'); c7.textContent = a.gemini_cost_usd != null ? `$${Number(a.gemini_cost_usd).toFixed(5)}` : '$0.00000'; tr.appendChild(c7);
    const c8 = document.createElement('td'); c8.textContent = a.groq_cost_usd != null ? `$${Number(a.groq_cost_usd).toFixed(5)}` : '$0.00000'; tr.appendChild(c8);
    const c9 = document.createElement('td'); const code9 = document.createElement('code'); code9.textContent = a.safe_sql || a.guardrail_reason || ''; c9.appendChild(code9); tr.appendChild(c9);
    const c10 = document.createElement('td');
    const btn = document.createElement('button');
    btn.className = 'sec';
    btn.textContent = 'Inspect';
    btn.addEventListener('click', () => inspectAudit(a.query_id));
    c10.appendChild(btn);
    tr.appendChild(c10);
    tbody.appendChild(tr);
  }
}

document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('tabAgent').addEventListener('click', () => switchPage('agent'));
  document.getElementById('tabAudit').addEventListener('click', () => switchPage('audit'));
  document.getElementById('connectBtn').addEventListener('click', connectToken);
  document.getElementById('askBtn').addEventListener('click', askAgent);
  document.getElementById('refreshAuditsBtn').addEventListener('click', loadAudits);
  document.getElementById('tokenInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') connectToken();
  });
  document.getElementById('qInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') askAgent();
  });
  document.querySelectorAll('.quick-q').forEach((btn) => {
    btn.addEventListener('click', () => setQ(btn.dataset.q));
  });
});
