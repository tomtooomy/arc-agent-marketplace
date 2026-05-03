// Arc Agent Marketplace — frontend logic

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const shortAddr = (a) => a ? `${a.slice(0, 6)}…${a.slice(-4)}` : '—';
const shortHash = (h) => h ? `${h.slice(0, 10)}…${h.slice(-6)}` : '—';
const fmtNum = (n, d = 0) => Number(n).toLocaleString(undefined, { maximumFractionDigits: d });

let CONFIG = { explorer: 'https://testnet.arcscan.app', default_goal: '', use_real_chain: false };

// -------------------------------------------------------------- bootstrap
async function bootstrap() {
  try {
    CONFIG = await (await fetch('/api/config')).json();
  } catch (_) {}

  // Set explorer links
  const explorer = CONFIG.explorer;
  $('#nav-explorer').href = explorer;
  $('#hero-explorer').href = explorer;
  $('#footer-explorer').href = explorer;

  // Default goal
  $('#goal').value = CONFIG.default_goal || '';

  await Promise.all([loadStats(), loadAgents(), loadJobs()]);
}

// -------------------------------------------------------------- stats
async function loadStats() {
  const res = await fetch('/api/stats');
  const s = await res.json();
  const bind = (k, v) => {
    const el = document.querySelector(`[data-stat="${k}"]`);
    if (el) el.textContent = v;
  };
  bind('total_agents', fmtNum(s.total_agents || 0));
  bind('total_jobs',   fmtNum(s.total_jobs   || 0));
  bind('settled_jobs', fmtNum(s.settled_jobs || 0));
  bind('total_usdc_volume', fmtNum(s.total_usdc_volume || 0, 2));

  const status = $('#hero-status');
  if (s.deployed) {
    status.innerHTML = `● Live on Arc Testnet · chain ${s.chain_id}`;
    status.classList.add('pill-ok'); status.classList.remove('pill-muted');
  } else {
    status.textContent = '○ Contracts not deployed yet — run scripts/deploy.py';
  }

  if (s.registry_addr) $('#reg-link').href  = `${s.explorer}/address/${s.registry_addr}`;
  if (s.registry_addr) $('#reg-link').textContent = s.registry_addr;
  if (s.escrow_addr)   $('#esc-link').href  = `${s.explorer}/address/${s.escrow_addr}`;
  if (s.escrow_addr)   $('#esc-link').textContent = s.escrow_addr;
  if (s.usdc_addr)     $('#usdc-link').href = `${s.explorer}/address/${s.usdc_addr}`;
  if (s.usdc_addr)     $('#usdc-link').textContent = s.usdc_addr;
}

// -------------------------------------------------------------- agents
async function loadAgents() {
  const res = await fetch('/api/agents');
  const { agents = [] } = await res.json();
  const grid = $('#agents-grid');

  if (agents.length === 0) {
    grid.innerHTML = `<div class="skeleton">No agents registered yet. Run <code>scripts/register_agents.py</code>.</div>`;
    return;
  }

  grid.innerHTML = agents.map(a => `
    <div class="agent-card">
      <div class="agent-top">
        <div class="agent-name">${escapeHtml(a.name)}</div>
        <span class="role-badge ${a.role}">${a.role}</span>
      </div>
      <div class="agent-addr">
        <a href="${a.explorer_url}" target="_blank" rel="noopener">${shortAddr(a.address)} ↗</a>
      </div>
      <div class="rep-row"><span>Reputation</span><span><b style="color:var(--text)">${a.reputation.toFixed(1)}%</b></span></div>
      <div class="rep-bar"><span style="width:${a.reputation}%"></span></div>
      <div class="agent-meta">
        <span>Jobs completed</span><span style="color:var(--text)">${a.jobs_completed}</span>
      </div>
    </div>
  `).join('');
}

// -------------------------------------------------------------- jobs
async function loadJobs() {
  const res = await fetch('/api/jobs');
  const { jobs = [] } = await res.json();
  const list = $('#jobs-list');

  if (jobs.length === 0) {
    list.innerHTML = `<div class="skeleton">No jobs posted yet. Scroll down &amp; click <b>Run demo</b>.</div>`;
    return;
  }

  list.innerHTML = jobs.map(j => {
    const statusCls = j.status === 'Settled' ? 'pill-ok'
                    : j.status === 'Rejected' ? 'pill-bad'
                    : 'pill-info';
    const specPreview = (j.spec || '').slice(0, 220);
    const delivPreview = (j.deliverable || '').trim();
    return `
      <div class="job-card">
        <div class="job-head">
          <div class="job-title">
            <span class="job-id">Job #${j.id}</span>
            <span>${escapeHtml(firstLine(j.spec) || 'Untitled')}</span>
          </div>
          <span class="pill ${statusCls}">${j.status}</span>
        </div>
        <div class="job-meta">
          <span><b>${j.amount_usdc.toFixed(2)}</b> USDC</span>
          <span>Client <b>${shortAddr(j.client)}</b></span>
          <span>Worker <b>${shortAddr(j.worker)}</b></span>
          <span>Reviewer <b>${shortAddr(j.reviewer)}</b></span>
        </div>
        ${specPreview ? `<div class="job-body"><pre>${escapeHtml(specPreview)}${j.spec.length > 220 ? '…' : ''}</pre></div>` : ''}
        ${delivPreview ? `<details class="job-body"><summary>Deliverable (${delivPreview.length} chars)</summary><pre>${escapeHtml(delivPreview)}</pre></details>` : ''}
      </div>`;
  }).join('');
}

function firstLine(s) { return (s || '').split('\n')[0].replace(/^#\s*/, '').slice(0, 120); }
function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

// -------------------------------------------------------------- demo runner
$('#run').onclick = async () => {
  const eventsEl = $('#events');
  const summaryEl = $('#summary');
  const statusEl = $('#run-status');
  const chainEl = $('#run-chain');

  eventsEl.innerHTML = '';
  summaryEl.innerHTML = '<span class="muted">Running…</span>';
  statusEl.className = 'pill pill-info'; statusEl.textContent = 'running';
  chainEl.className = 'pill pill-muted'; chainEl.textContent = CONFIG.use_real_chain ? 'Arc Testnet' : 'MockChain';
  $('#run').disabled = true;

  const goal = $('#goal').value.trim();
  const mock = $('#mock').checked;

  try {
    const res = await fetch('/api/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ goal, mock }),
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || 'unknown error');

    for (const e of data.events) {
      pushEvent(e);
      if (e.step === 'done') showSummary(e);
      await new Promise(r => setTimeout(r, 100));
    }
    statusEl.className = 'pill pill-ok'; statusEl.textContent = 'done';

    // Refresh live data in background
    loadStats(); loadAgents(); loadJobs();
  } catch (err) {
    pushEvent({ step: 'error', message: err.message }, 'err');
    summaryEl.innerHTML = `<span style="color:var(--bad)">${err.message}</span>`;
    statusEl.className = 'pill pill-bad'; statusEl.textContent = 'error';
  } finally {
    $('#run').disabled = false;
  }
};

function pushEvent(e, extraCls = '') {
  const eventsEl = $('#events');
  const label = (e.step || 'event').toUpperCase();
  const cls = e.step === 'done' ? 'done' : extraCls;
  const el = document.createElement('div');
  el.className = `event ${cls}`;
  el.innerHTML = `
    <div class="event-head"><b>${label}</b><span>${new Date().toLocaleTimeString()}</span></div>
    <pre>${escapeHtml(renderEvent(e))}</pre>`;
  eventsEl.appendChild(el);
  eventsEl.scrollTop = eventsEl.scrollHeight;
}

function renderEvent(e) {
  const { step, ...rest } = e;
  switch (step) {
    case 'setup':
      return `Chain: ${rest.chain}\nGoal: ${rest.goal}`;
    case 'register':
      return `${rest.agent}  [${rest.role}]  ${rest.address}`;
    case 'spec':
      return `Title: ${rest.title}\nFormat: ${rest.format}\nBudget: ${rest.budget_usdc} USDC\n\nCriteria:\n- ${(rest.criteria || []).join('\n- ')}`;
    case 'select':
      return `Worker: ${rest.worker}\nReviewer: ${rest.reviewer}`;
    case 'assign':
      return `Job #${rest.job_id} — escrow funded ${rest.amount_usdc} USDC`;
    case 'deliver':
      return rest.deliverable;
    case 'review': {
      const detail = (rest.details || []).map(d => `${d.satisfied ? '✓' : '✗'} ${d.criterion}`).join('\n');
      return `Verdict: ${rest.approved ? 'APPROVED' : 'REJECTED'}   Score: ${rest.score}/100\n\n${rest.rationale}\n\n${detail}`;
    }
    case 'done':
      return `Settled · Job #${rest.job.id} · ${rest.job.amount_usdc} USDC · ${rest.job.tx_hashes.length} txs`;
    case 'error':
      return rest.message || JSON.stringify(rest);
    default:
      return JSON.stringify(rest, null, 2);
  }
}

function showSummary(done) {
  const j = done.job;
  const reps = done.reputations || [];
  const txLinks = j.tx_hashes.map((h, i) => {
    const url = (j.explorer_tx_urls || [])[i];
    const display = shortHash(h.startsWith('0x') ? h : '0x' + h);
    return url
      ? `<a href="${url}" target="_blank" rel="noopener">${display} ↗</a>`
      : `<span class="nolink mono">${display}</span>`;
  }).join('');

  $('#summary').innerHTML = `
    <div class="summary-grid">
      <div class="k">Job</div><div>#${j.id}</div>
      <div class="k">Status</div><div><span class="pill ${done.approved ? 'pill-ok' : 'pill-bad'}">${j.status}</span></div>
      <div class="k">Amount</div><div>${j.amount_usdc.toFixed(2)} USDC</div>
      <div class="k">Score</div><div>${done.score}/100</div>
    </div>
    <div class="field-label" style="margin-top:6px;">Transactions</div>
    <div class="tx-list">${txLinks || '<span class="muted small">—</span>'}</div>
    <div class="field-label" style="margin-top:14px;">Final reputation</div>
    <div class="rep-mini">
      ${reps.map(a => `
        <div class="item">
          <div class="name">${escapeHtml(a.name)}</div>
          <div class="val">${a.role} · ${a.reputation.toFixed(1)}% · ${a.jobs} job(s)</div>
          <div class="rep-bar" style="margin-top:6px"><span style="width:${a.reputation}%"></span></div>
        </div>`).join('')}
    </div>`;
}

bootstrap();
