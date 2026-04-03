const sources = {
  all: {
    label: 'Tudo',
    files: [
      { key: 'pokerstars', path: '../mesas.json' },
      { key: 'ggpoker', path: '../mesas_ggpoker.json' },
    ],
  },
  pokerstars: {
    label: 'PokerStars',
    files: [{ key: 'pokerstars', path: '../mesas.json' }],
  },
  ggpoker: {
    label: 'GGpoker',
    files: [{ key: 'ggpoker', path: '../mesas_ggpoker.json' }],
  },
};

const state = {
  loaded: [],
  selectedSource: 'all',
  search: '',
  sort: 'default',
  health: null,
};

const sourceSelect = document.querySelector('#sourceSelect');
const searchInput = document.querySelector('#searchInput');
const sortSelect = document.querySelector('#sortSelect');
const refreshButton = document.querySelector('#refreshButton');
const statusBadge = document.querySelector('#statusBadge');
const statsGrid = document.querySelector('#statsGrid');
const resultCount = document.querySelector('#resultCount');
const tableHead = document.querySelector('#tableHead');
const tableBody = document.querySelector('#tableBody');
const emptyState = document.querySelector('#emptyState');
const runFeedback = document.querySelector('#runFeedback');
const appStatusGrid = document.querySelector('#appStatusGrid');
const loadingIndicator = document.querySelector('#loadingIndicator');
const logsDetails = document.querySelector('#logsDetails');
const logsContent = document.querySelector('#logsContent');
const toast = document.querySelector('#toast');

let toastTimer = null;

function populateSourceSelect() {
  Object.entries(sources).forEach(([key, value]) => {
    const option = document.createElement('option');
    option.value = key;
    option.textContent = value.label;
    sourceSelect.appendChild(option);
  });
}

function normalizePokerStarsRow(row) {
  return {
    source: 'pokerstars',
    title: row.nome || row.jogo || '-',
    subtitle: row.jogo || '-',
    buyIn: row.buy_in || '-',
    activity: String(row.inscritos ?? 0),
    gtd: row.gtd || row.total_premios || '-',
    extra: row.total_premios || '-',
    raw: row,
  };
}

function normalizeGGPokerRow(row) {
  return {
    source: 'ggpoker',
    title: row.event_name || '-',
    subtitle: row.status || '-',
    buyIn: row.buy_in || '-',
    activity: String(row.players ?? 0),
    gtd: row.gtd || row.prize || '-',
    extra: row.prize || '-',
    raw: row,
  };
}

function parseMoney(value) {
  if (!value) return 0;
  const cleaned = String(value)
    .replace(/US\$/gi, '$')
    .replace(/[^0-9.,KMB$-]/gi, '')
    .replace('$', '');

  const suffix = cleaned.match(/[KMB]$/i)?.[0]?.toUpperCase();
  const numeric = cleaned.replace(/[KMB]$/i, '').replace(/\./g, '').replace(',', '.');
  let amount = Number.parseFloat(numeric);
  if (Number.isNaN(amount)) return 0;
  if (suffix === 'K') amount *= 1000;
  if (suffix === 'M') amount *= 1000000;
  if (suffix === 'B') amount *= 1000000000;
  return amount;
}

function parseCount(value) {
  const match = String(value || '').match(/\d+/g);
  if (!match) return 0;
  return Number.parseInt(match.join(''), 10);
}

async function fetchJson(path) {
  const response = await fetch(path, { cache: 'no-store' });
  if (!response.ok) {
    throw new Error(`Falha ao carregar ${path}`);
  }
  return response.json();
}

async function loadSourceData() {
  statusBadge.textContent = 'Carregando dados';

  const requested = sources[state.selectedSource].files;
  const loaded = [];

  for (const entry of requested) {
    try {
      const rows = await fetchJson(entry.path);
      const normalized = rows.map((row) => (
        entry.key === 'pokerstars' ? normalizePokerStarsRow(row) : normalizeGGPokerRow(row)
      ));
      loaded.push(...normalized);
    } catch (error) {
      console.error(error);
    }
  }

  state.loaded = loaded;
  statusBadge.textContent = loaded.length ? 'Dados atualizados' : 'Sem dados';
  render();
}

async function loadHealth() {
  try {
    const response = await fetch('/api/health', { cache: 'no-store' });
    if (!response.ok) {
      throw new Error('Falha ao consultar health');
    }
    const payload = await response.json();
    state.health = payload.apps || null;
  } catch (error) {
    state.health = null;
  }

  renderHealth();
}

function renderHealth() {
  const poker = state.health?.pokerstars?.open;
  const ggpoker = state.health?.ggpoker?.open;

  const cards = [
    {
      key: 'pokerstars',
      title: 'PokerStars',
      open: poker,
      description: poker ? 'Janela detectada e pronta para captura.' : 'Janela não detectada. Abra o lobby antes de extrair.',
    },
    {
      key: 'ggpoker',
      title: 'GGpoker',
      open: ggpoker,
      description: ggpoker ? 'Janela detectada e pronta para captura.' : 'Janela não detectada no momento.',
    },
  ];

  appStatusGrid.innerHTML = cards.map((card) => `
    <article class="app-status-card">
      <div>
        <p class="app-status-title">${card.title}</p>
        <p class="app-status-copy">${card.description}</p>
      </div>
      <span class="app-status-pill ${card.open ? 'online' : 'offline'}">
        ${card.open ? 'Aberto' : 'Fechado'}
      </span>
    </article>
  `).join('');
}

function renderRunFeedback(message, tone = 'success') {
  runFeedback.textContent = message;
  runFeedback.classList.remove('hidden', 'success', 'error');
  runFeedback.classList.add(tone);
}

function hideRunFeedback() {
  runFeedback.classList.add('hidden');
  runFeedback.classList.remove('success', 'error');
  runFeedback.textContent = '';
}

function setExtracting(isExtracting) {
  refreshButton.disabled = isExtracting;
  loadingIndicator.classList.toggle('hidden', !isExtracting);
}

function renderExtractionLogs(results = []) {
  if (!results.length) {
    logsContent.textContent = 'Nenhuma extração executada ainda.';
    return;
  }

  const text = results.map((item) => {
    const header = `[${item.source}] ${item.skipped ? 'IGNORADO' : (item.ok ? 'OK' : 'ERRO')}`;
    const lines = [header];

    if (item.skipped) {
      lines.push(`motivo: ${item.reason || 'app fechado'}`);
    }

    const stdout = (item.stdout || '').trim();
    const stderr = (item.stderr || '').trim();

    if (stdout) {
      lines.push('stdout:');
      lines.push(stdout);
    }

    if (stderr) {
      lines.push('stderr:');
      lines.push(stderr);
    }

    return lines.join('\n');
  }).join('\n\n------------------------------\n\n');

  logsContent.textContent = text;
}

function showToast(message) {
  toast.textContent = message;
  toast.classList.remove('hidden');

  if (toastTimer) {
    clearTimeout(toastTimer);
  }

  toastTimer = setTimeout(() => {
    toast.classList.add('hidden');
  }, 2600);
}

async function triggerExtraction() {
  setExtracting(true);
  statusBadge.textContent = 'Executando extratores';
  hideRunFeedback();

  try {
    await loadHealth();

    const response = await fetch('/api/refresh', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ source: state.selectedSource }),
    });

    const payload = await response.json();
    renderExtractionLogs(payload.results || []);

    if (!response.ok || !payload.ok) {
      const summary = (payload.results || [])
        .map((item) => {
          if (item.skipped) {
            return `${item.source}: ignorado (${item.reason || 'app fechado'})`;
          }
          return `${item.source}: erro (${item.returncode})\n${item.stderr || item.stdout || ''}`;
        })
        .join('\n\n');
      renderRunFeedback(summary || payload.error || 'Falha ao executar extratores.', 'error');
      statusBadge.textContent = 'Nenhum app aberto para extrair';
      logsDetails.open = true;
      return;
    }

    const summary = payload.results
      .map((item) => {
        if (item.skipped) {
          return `${item.source}: ignorado (${item.reason || 'app fechado'})`;
        }
        return `${item.source}: ok\n${(item.stdout || '').trim()}`.trim();
      })
      .join('\n\n');
    // Success details stay in the collapsible logs panel; avoid green inline feedback.
    hideRunFeedback();
    statusBadge.textContent = 'Extração concluída';
    showToast('Extração concluída com sucesso.');
    await loadSourceData();
    await loadHealth();
  } catch (error) {
    renderRunFeedback(
      'Não foi possível acionar a extração. Abra a interface usando viewer_server.py em vez de python -m http.server.',
      'error'
    );
    statusBadge.textContent = 'Servidor indisponível';
    logsDetails.open = true;
  } finally {
    setExtracting(false);
  }
}

function filterRows(rows) {
  const term = state.search.trim().toLowerCase();
  if (!term) return rows;

  return rows.filter((row) => {
    const haystack = [row.title, row.subtitle, row.buyIn, row.gtd, row.extra]
      .join(' ')
      .toLowerCase();
    return haystack.includes(term);
  });
}

function sortRows(rows) {
  const copy = [...rows];

  if (state.sort === 'buy_in_desc') {
    copy.sort((a, b) => parseMoney(b.buyIn) - parseMoney(a.buyIn));
  } else if (state.sort === 'players_desc') {
    copy.sort((a, b) => parseCount(b.activity) - parseCount(a.activity));
  } else if (state.sort === 'gtd_desc') {
    copy.sort((a, b) => parseMoney(b.gtd || b.extra) - parseMoney(a.gtd || a.extra));
  }

  return copy;
}

function getVisibleRows() {
  return sortRows(filterRows(state.loaded));
}

function renderStats(rows) {
  const total = rows.length;
  const highestBuyIn = rows.reduce((max, row) => Math.max(max, parseMoney(row.buyIn)), 0);
  const highestPool = rows.reduce((max, row) => Math.max(max, parseMoney(row.gtd || row.extra)), 0);
  const busiest = rows.reduce((max, row) => Math.max(max, parseCount(row.activity)), 0);

  const stats = [
    { label: 'Mesas listadas', value: String(total) },
    { label: 'Maior buy-in', value: highestBuyIn ? formatCurrency(highestBuyIn) : '-' },
    { label: 'Maior GTD / prize', value: highestPool ? formatCurrency(highestPool) : '-' },
    { label: 'Maior movimento', value: busiest ? String(busiest) : '-' },
  ];

  statsGrid.innerHTML = stats.map((stat) => `
    <article class="stat-card">
      <p class="stat-label">${stat.label}</p>
      <p class="stat-value">${stat.value}</p>
    </article>
  `).join('');
}

function formatCurrency(amount) {
  return new Intl.NumberFormat('pt-BR', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 2,
  }).format(amount);
}

function renderTable(rows) {
  tableHead.innerHTML = `
    <tr>
      <th>Origem</th>
      <th>Evento / Mesa</th>
      <th>Status / Jogo</th>
      <th>Buy-in</th>
      <th>Jogadores</th>
      <th>GTD / Premio</th>
      <th>Extra</th>
    </tr>
  `;

  tableBody.innerHTML = rows.map((row) => `
    <tr>
      <td><span class="source-pill ${row.source}">${row.source}</span></td>
      <td>${escapeHtml(row.title)}</td>
      <td>${escapeHtml(row.subtitle)}</td>
      <td>${escapeHtml(row.buyIn)}</td>
      <td>${escapeHtml(row.activity)}</td>
      <td>${escapeHtml(row.gtd)}</td>
      <td>${escapeHtml(row.extra)}</td>
    </tr>
  `).join('');
}

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function render() {
  const rows = getVisibleRows();
  renderStats(rows);
  renderTable(rows);

  resultCount.textContent = `${rows.length} resultado(s)`;
  emptyState.classList.toggle('hidden', state.loaded.length > 0);
}

sourceSelect.addEventListener('change', async (event) => {
  state.selectedSource = event.target.value;
  await loadSourceData();
  await loadHealth();
});

searchInput.addEventListener('input', (event) => {
  state.search = event.target.value;
  render();
});

sortSelect.addEventListener('change', (event) => {
  state.sort = event.target.value;
  render();
});

refreshButton.addEventListener('click', triggerExtraction);

populateSourceSelect();
loadSourceData();
loadHealth();
