let bearerToken = '';
let currentPk = '';
let pendingPlan = null;

function authHeaders(extra = {}) {
  const h = {...extra};
  if (bearerToken) h['Authorization'] = `Bearer ${bearerToken}`;
  return h;
}

async function connect() {
  bearerToken = document.getElementById('tokenInput').value.trim();
  const statusEl = document.getElementById('authStatus');
  if (!bearerToken) return;
  const res = await fetch('/api/me', {headers: authHeaders()});
  if (!res.ok) {
    statusEl.textContent = `Authentication failed (${res.status}).`;
    statusEl.style.color = '#fca5a5';
    return;
  }
  const me = await res.json();
  statusEl.textContent = `Connected as ${me.subject}`;
  statusEl.style.color = '#86efac';
  document.getElementById('tenantName').textContent = me.display_name;
  document.getElementById('schemaDemoCard').style.display = me.demo_mode ? 'block' : 'none';

  const sel = document.getElementById('tableSelect');
  sel.textContent = '';
  for (const tbl of Object.keys(me.live_schema || {})) {
    const opt = document.createElement('option');
    opt.value = tbl;
    opt.textContent = tbl;
    sel.appendChild(opt);
  }
  await loadRows();
  await loadAudits();
}

async function loadRows() {
  const tbl = document.getElementById('tableSelect').value;
  if (!tbl || !bearerToken) return;
  document.getElementById('tableTitle').textContent = `Live Rows: ${tbl}`;
  const res = await fetch(`/api/db/records?table=${encodeURIComponent(tbl)}`, {headers: authHeaders()});
  if (!res.ok) return;
  const d = await res.json();
  currentPk = d.pk || '';

  const head = document.getElementById('rowsHead');
  head.textContent = '';
  const hr = document.createElement('tr');
  for (const col of d.columns) {
    const th = document.createElement('th');
    th.textContent = col;
    hr.appendChild(th);
  }
  const thAct = document.createElement('th');
  thAct.textContent = 'Actions';
  hr.appendChild(thAct);
  head.appendChild(hr);

  const body = document.getElementById('rowsBody');
  body.textContent = '';
  for (const row of (d.rows || [])) {
    const tr = document.createElement('tr');
    for (const col of d.columns) {
      const td = document.createElement('td');
      td.textContent = String(row[col] ?? '');
      tr.appendChild(td);
    }
    const tdAct = document.createElement('td');
    const delBtn = document.createElement('button');
    delBtn.className = 'danger';
    delBtn.textContent = 'Delete';
    delBtn.addEventListener('click', () => deleteRow(tbl, row[currentPk]));
    tdAct.appendChild(delBtn);
    tr.appendChild(tdAct);
    body.appendChild(tr);
  }
}

async function writeRow(method) {
  const tbl = document.getElementById('tableSelect').value;
  const msgEl = document.getElementById('writeMsg');
  let data;
  try {
    data = JSON.parse(document.getElementById('jsonData').value || '{}');
  } catch {
    msgEl.textContent = 'Invalid JSON payload.';
    msgEl.style.color = '#fca5a5';
    return;
  }
  const payload = {table: tbl, data};
  if (method === 'PATCH') {
    const rid = Number(document.getElementById('editRowId').value);
    if (!rid) { msgEl.textContent = 'Enter Row ID for update.'; return; }
    if (!window.confirm(`Confirm updating row ${rid} in ${tbl}?`)) return;
    payload.row_id = rid;
  }
  const res = await fetch('/api/db/records', {
    method,
    headers: authHeaders({'Content-Type': 'application/json'}),
    body: JSON.stringify(payload),
  });
  const d = await res.json();
  msgEl.textContent = d.message || d.detail;
  msgEl.style.color = res.ok ? '#86efac' : '#fca5a5';
  await loadRows();
  await loadAudits();
}

async function deleteRow(tbl, rowId) {
  if (!window.confirm(`Confirm deleting row ${rowId} from ${tbl}?`)) return;
  const res = await fetch(`/api/db/records?table=${encodeURIComponent(tbl)}&row_id=${encodeURIComponent(rowId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  });
  const d = await res.json();
  const msgEl = document.getElementById('writeMsg');
  msgEl.textContent = d.message || d.detail;
  msgEl.style.color = res.ok ? '#86efac' : '#fca5a5';
  await loadRows();
  await loadAudits();
}

async function mutateSchema(action) {
  const res = await fetch('/api/demo/mutate', {
    method: 'POST',
    headers: authHeaders({'Content-Type': 'application/json'}),
    body: JSON.stringify({action}),
  });
  const d = await res.json();
  document.getElementById('writeMsg').textContent = d.message || d.detail;
  await connect();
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
    const c1 = document.createElement('td'); const k1 = document.createElement('code'); k1.textContent = a.tenant_id; c1.appendChild(k1); tr.appendChild(c1);
    const c2 = document.createElement('td'); c2.textContent = a.question; tr.appendChild(c2);
    const c3 = document.createElement('td'); const b = document.createElement('span'); b.className = `badge ${a.status.includes('blocked') ? 'err' : 'ok'}`; b.textContent = a.status; c3.appendChild(b); tr.appendChild(c3);
    const c4 = document.createElement('td'); c4.textContent = String(a.row_count); tr.appendChild(c4);
    const c5 = document.createElement('td'); const k5 = document.createElement('code'); k5.textContent = a.safe_sql || a.guardrail_reason || ''; c5.appendChild(k5); tr.appendChild(c5);
    tbody.appendChild(tr);
  }
}

async function previewNLWrite() {
  const msgEl = document.getElementById('nlMsg');
  const box = document.getElementById('previewBox');
  const instruction = document.getElementById('nlInput').value.trim();
  if (!instruction || !bearerToken) return;
  msgEl.textContent = 'Generating safe write preview...';
  msgEl.style.color = '#94a3b8';
  box.style.display = 'none';
  pendingPlan = null;

  const res = await fetch('/api/db/nl-preview', {
    method: 'POST',
    headers: authHeaders({'Content-Type': 'application/json'}),
    body: JSON.stringify({instruction}),
  });
  const d = await res.json();
  if (!res.ok) {
    msgEl.textContent = d.detail || 'Preview blocked.';
    msgEl.style.color = '#fca5a5';
    await loadAudits();
    return;
  }
  pendingPlan = d;
  document.getElementById('previewSummary').textContent = d.summary;
  const warnEl = document.getElementById('previewWarning');
  if (d.warning) {
    warnEl.textContent = d.warning;
    warnEl.style.display = 'block';
    document.getElementById('nlConfirmBtn').disabled = true;
    document.getElementById('nlConfirmBtn').style.opacity = '0.45';
  } else {
    warnEl.style.display = 'none';
    document.getElementById('nlConfirmBtn').disabled = false;
    document.getElementById('nlConfirmBtn').style.opacity = '1';
  }
  document.getElementById('previewBefore').textContent = d.before_row
    ? `Current row: ${JSON.stringify(d.before_row)}`
    : 'New row to insert.';
  box.style.display = 'block';
  msgEl.textContent = d.warning ? 'Please add the missing details above and preview again.' : 'Review preview above and click Confirm & Execute.';
  msgEl.style.color = d.warning ? '#fcd34d' : '#e2e8f0';
}

async function confirmNLWrite() {
  if (!pendingPlan) return;
  const msgEl = document.getElementById('nlMsg');
  const box = document.getElementById('previewBox');
  const plan = pendingPlan;
  pendingPlan = null;
  box.style.display = 'none';

  let res;
  if (plan.action === 'insert') {
    res = await fetch('/api/db/records', {
      method: 'POST',
      headers: authHeaders({'Content-Type': 'application/json'}),
      body: JSON.stringify({table: plan.table, data: plan.data}),
    });
  } else if (plan.action === 'update') {
    res = await fetch('/api/db/records', {
      method: 'PATCH',
      headers: authHeaders({'Content-Type': 'application/json'}),
      body: JSON.stringify({table: plan.table, row_id: plan.row_id, data: plan.data}),
    });
  } else if (plan.action === 'delete') {
    res = await fetch(`/api/db/records?table=${encodeURIComponent(plan.table)}&row_id=${encodeURIComponent(plan.row_id)}`, {
      method: 'DELETE',
      headers: authHeaders(),
    });
  }
  const d = await res.json();
  msgEl.textContent = d.message || d.detail;
  msgEl.style.color = res.ok ? '#86efac' : '#fca5a5';
  await loadRows();
  await loadAudits();
}

document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('connectBtn').addEventListener('click', connect);
  document.getElementById('tableSelect').addEventListener('change', loadRows);
  document.getElementById('refreshRowsBtn').addEventListener('click', loadRows);
  document.getElementById('refreshAuditsBtn').addEventListener('click', loadAudits);
  document.getElementById('insertBtn').addEventListener('click', () => writeRow('POST'));
  document.getElementById('updateBtn').addEventListener('click', () => writeRow('PATCH'));
  document.getElementById('nlPreviewBtn').addEventListener('click', previewNLWrite);
  document.getElementById('nlConfirmBtn').addEventListener('click', confirmNLWrite);
  document.getElementById('nlCancelBtn').addEventListener('click', () => {
    pendingPlan = null;
    document.getElementById('previewBox').style.display = 'none';
    document.getElementById('nlMsg').textContent = 'Cancelled.';
  });
  document.querySelectorAll('.mutate-btn').forEach((b) => {
    b.addEventListener('click', () => mutateSchema(b.dataset.mutate));
  });
});
