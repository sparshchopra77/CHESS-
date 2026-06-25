/* app.js — ChessAnalyzer Pro main application logic */
'use strict';

// ── State ──────────────────────────────────────────────────────────────────
let analysisData = null;
let currentMoveIndex = -1;
let autoPlayTimer = null;
let evalChartInstance = null;
let gaugeWhiteInst = null;
let gaugeBlackInst = null;
let _analysisStartTime = null;
let _elapsedTimer = null;

// ── Tab switching ──────────────────────────────────────────────────────────
function switchTab(tab) {
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  document.getElementById('tab' + tab.charAt(0).toUpperCase() + tab.slice(1)).classList.add('active');
  document.getElementById('panel' + tab.charAt(0).toUpperCase() + tab.slice(1)).classList.add('active');
}

// ── Analysis submission ────────────────────────────────────────────────────
async function startAnalysis() {
  const urlVal = document.getElementById('urlInput').value.trim();
  const pgnVal = document.getElementById('pgnInput').value.trim();
  if (!urlVal && !pgnVal) { showToast('Please enter a Chess.com URL or PGN.'); return; }

  const btn = document.getElementById('analyzeBtn');
  btn.disabled = true;
  document.getElementById('btnText').textContent = 'Analyzing…';

  // Reset steps for new analysis
  _stepsDone.clear();
  document.getElementById('progressSteps').innerHTML = '';

  showSection('progress');
  setProgress(0, 'Submitting game…');
  _startElapsedTimer();

  const body = urlVal ? { url: urlVal } : { pgn: pgnVal };

  try {
    const res = await fetch('/api/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Server error');
    }
    const { analysis_id } = await res.json();
    await streamProgress(analysis_id);
    await loadResults(analysis_id);
  } catch (e) {
    showToast(e.message || 'Analysis failed. Check console for details.');
    showSection('hero');
  } finally {
    btn.disabled = false;
    document.getElementById('btnText').textContent = 'Analyze Game';
    _stopElapsedTimer();
  }
}

function streamProgress(id) {
  return new Promise((resolve, reject) => {
    const es = new EventSource(`/api/status/${id}`);
    const steps = [];
    es.addEventListener('progress', e => {
      const d = JSON.parse(e.data);
      setProgress(d.progress, d.message);
      addStep(steps, d.message, d.progress);
      if (d.status === 'completed') { es.close(); resolve(); }
      if (d.status === 'error') { es.close(); reject(new Error(d.error || 'Error')); }
    });
    es.onerror = () => { es.close(); resolve(); }; // fallback: try loading anyway
  });
}

async function loadResults(id) {
  const res = await fetch(`/api/analysis/${id}`);
  if (!res.ok) throw new Error('Could not load analysis results.');
  analysisData = await res.json();
  renderResults();
  showSection('results');
}

// ── Progress helpers ───────────────────────────────────────────────────────
function setProgress(pct, msg) {
  document.getElementById('progressBar').style.width = pct + '%';
  document.getElementById('progressMsg').textContent = msg;
  // Update % stat
  const pctEl = document.getElementById('statPct');
  if (pctEl) pctEl.textContent = Math.round(pct) + '%';
  // Extract position count from message like "Analyzing position 12/47"
  const posMatch = msg.match(/(\d+)\/(\d+)/);
  if (posMatch) {
    const posEl = document.getElementById('statPos');
    if (posEl) posEl.textContent = posMatch[1] + '/' + posMatch[2];
  }
}

let _stepsDone = new Set();
function addStep(arr, msg, pct) {
  if (_stepsDone.has(msg)) return;
  _stepsDone.add(msg);
  const el = document.createElement('div');
  el.className = 'step-item ' + (pct >= 100 ? 'done' : 'active');
  el.innerHTML = (pct >= 100 ? '&#10003; ' : '&#9889; ') + msg;
  document.getElementById('progressSteps').appendChild(el);
  // Mark previous steps as done
  document.querySelectorAll('.step-item.active').forEach((s, i, arr2) => {
    if (i < arr2.length - 1) { s.classList.remove('active'); s.classList.add('done'); }
  });
}

function _startElapsedTimer() {
  _stopElapsedTimer();
  _analysisStartTime = Date.now();
  _elapsedTimer = setInterval(() => {
    const el = document.getElementById('statElapsed');
    if (el) el.textContent = Math.round((Date.now() - _analysisStartTime) / 1000) + 's';
  }, 500);
}

function _stopElapsedTimer() {
  if (_elapsedTimer) { clearInterval(_elapsedTimer); _elapsedTimer = null; }
}

// ── Section visibility ─────────────────────────────────────────────────────
function showSection(name) {
  document.getElementById('progressSection').style.display = name === 'progress' ? 'flex' : 'none';
  document.getElementById('resultsSection').style.display = name === 'results' ? 'block' : 'none';
  document.querySelector('.hero').style.display = name === 'hero' ? 'flex' : 'none';
  // Only scroll to top when entering progress or hero — never on move navigation
  if (name === 'progress' || name === 'hero') window.scrollTo({ top: 0, behavior: 'smooth' });
}

// ── Render results ─────────────────────────────────────────────────────────
function renderResults() {
  const d = analysisData;
  renderGameBanner(d.game_info);
  renderOpeningBar(d.opening_info);
  renderMoveTable(d.moves);
  renderStats(d.white_stats, d.black_stats);
  renderEvalGraph(d.eval_graph, d.moves);
  renderCriticalMoments(d.critical_moments);
  // Start at beginning
  goToStart();
}

// ── Game Banner ────────────────────────────────────────────────────────────
function renderGameBanner(gi) {
  const result = gi.result === '1-0' ? 'White wins' : gi.result === '0-1' ? 'Black wins' : gi.result === '1/2-1/2' ? 'Draw' : '*';
  const tc = gi.time_control ? formatTC(gi.time_control) : '';
  document.getElementById('gameBanner').innerHTML = `
    <div class="banner-players">
      <span class="player-white">♔ ${gi.white}${gi.white_rating ? ' (' + gi.white_rating + ')' : ''}</span>
      <span class="banner-vs">vs</span>
      <span class="player-black">♚ ${gi.black}${gi.black_rating ? ' (' + gi.black_rating + ')' : ''}</span>
    </div>
    <div class="banner-result">${result}</div>
    <div class="banner-meta">
      ${gi.date ? `<span class="meta-item">📅 ${gi.date}</span>` : ''}
      ${tc ? `<span class="meta-item">⏱ ${tc}</span>` : ''}
      ${gi.event && gi.event !== '?' ? `<span class="meta-item">🏆 ${gi.event}</span>` : ''}
      <span class="meta-item">🔢 ${Math.ceil(gi.total_moves / 2)} moves</span>
    </div>`;
  // Board player labels
  document.getElementById('boardPlayerWhite').textContent = '♔ ' + gi.white + (gi.white_rating ? ' (' + gi.white_rating + ')' : '');
  document.getElementById('boardPlayerBlack').textContent = '♚ ' + gi.black + (gi.black_rating ? ' (' + gi.black_rating + ')' : '');
}

function formatTC(tc) {
  if (!tc || tc === '?' || tc === '-') return '';
  if (tc.includes('+')) { const [b, i] = tc.split('+'); return `${Math.round(b / 60)}+${i}`; }
  return Math.round(parseInt(tc) / 60) + 'm';
}

// ── Opening Bar ────────────────────────────────────────────────────────────
function renderOpeningBar(oi) {
  const bar = document.getElementById('openingBar');
  if (!oi || !oi.name) { bar.style.display = 'none'; return; }
  bar.style.display = 'flex';
  bar.innerHTML = `
    ${oi.eco ? `<span class="opening-eco">${oi.eco}</span>` : ''}
    <span class="opening-name">${oi.name}</span>
    ${oi.total_games > 0 ? `<div class="opening-stats">
      <span class="os-w">W: ${oi.white_wins_pct}%</span>
      <span class="os-d">D: ${oi.draws_pct}%</span>
      <span class="os-b">B: ${oi.black_wins_pct}%</span>
    </div>`: ''}
    ${oi.book_moves ? `<span class="meta-item" style="margin-left:auto;font-size:.75rem;color:var(--text3)">📚 ${oi.book_moves} book moves</span>` : ''}`;
}

// ── Move Table ─────────────────────────────────────────────────────────────
function renderMoveTable(moves) {
  const tbody = document.getElementById('moveTableBody');
  tbody.innerHTML = '';
  const whites = moves.filter(m => m.color === 'white');
  const blacks = moves.filter(m => m.color === 'black');
  const maxRows = Math.max(whites.length, blacks.length);
  for (let i = 0; i < maxRows; i++) {
    const w = whites[i], b = blacks[i];
    const mn = w ? w.move_number : blacks[i].move_number;
    const tr = document.createElement('tr');
    tr.innerHTML = `
      <td style="color:var(--text3);font-size:.75rem;width:28px">${mn}</td>
      <td>${w ? moveBtnHTML(w) : ''}</td>
      <td>${w ? clsBadge(w.classification, w.symbol) : ''}</td>
      <td>${b ? moveBtnHTML(b) : ''}</td>
      <td>${b ? clsBadge(b.classification, b.symbol) : ''}</td>`;
    tbody.appendChild(tr);
  }
}

function moveBtnHTML(m) {
  return `<button class="move-btn" onclick="jumpToMove(${m.move_index})">${m.move_san}</button>`;
}

function clsBadge(cls, sym) {
  if (!sym && cls === 'book') return `<span class="cls-badge cls-book">book</span>`;
  if (!sym && cls === 'forced') return '';
  if (!sym && cls === 'good') return '';
  return `<span class="cls-badge cls-${cls}">${sym || cls}</span>`;
}

// ── Navigation ─────────────────────────────────────────────────────────────
function jumpToMove(idx) {
  stopAutoPlay();
  currentMoveIndex = idx;
  renderCurrentPosition();
}
function nextMove() {
  stopAutoPlay();
  if (currentMoveIndex < analysisData.moves.length - 1) { currentMoveIndex++; renderCurrentPosition(); }
}
function prevMove() {
  stopAutoPlay();
  if (currentMoveIndex > -1) { currentMoveIndex--; renderCurrentPosition(); }
}
function goToStart() { stopAutoPlay(); currentMoveIndex = -1; renderCurrentPosition(); }
function goToEnd() { stopAutoPlay(); currentMoveIndex = analysisData.moves.length - 1; renderCurrentPosition(); }
function flipBoard() { boardFlipped = !boardFlipped; renderCurrentPosition(); }

function toggleAutoPlay() {
  if (autoPlayTimer) { stopAutoPlay(); return; }
  document.getElementById('autoPlayBtn').textContent = '⏸';
  autoPlayTimer = setInterval(() => {
    if (currentMoveIndex >= analysisData.moves.length - 1) { stopAutoPlay(); return; }
    currentMoveIndex++;
    renderCurrentPosition();
  }, 800);
}
function stopAutoPlay() {
  if (autoPlayTimer) { clearInterval(autoPlayTimer); autoPlayTimer = null; }
  document.getElementById('autoPlayBtn').textContent = '▶';
}

// ── Board rendering ────────────────────────────────────────────────────────
function renderCurrentPosition() {
  const moves = analysisData.moves;
  const bCanvas = document.getElementById('boardCanvas');
  const aCanvas = document.getElementById('arrowCanvas');
  const SIZE = 480;

  let fen, lastUci = '', move = null;
  if (currentMoveIndex < 0) {
    fen = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
  } else {
    move = moves[currentMoveIndex];
    fen = move.fen_after;
    lastUci = move.move_uci;
  }

  drawBoard(bCanvas, fen, lastUci, SIZE);
  clearArrows(aCanvas);

  // Draw arrows
  if (move) {
    // Played move arrow (purple)
    if (move.move_uci && move.move_uci.length >= 4)
      drawArrow(aCanvas, move.move_uci.slice(0, 2), move.move_uci.slice(2, 4), COLORS.playedArrow, SIZE);
    // Best move arrow (green) if different
    if (move.best_uci && move.best_uci !== move.move_uci && move.best_uci.length >= 4)
      drawArrow(aCanvas, move.best_uci.slice(0, 2), move.best_uci.slice(2, 4), COLORS.bestArrow, SIZE);
  }

  // Eval bar
  const egData = analysisData.eval_graph;
  const egEntry = currentMoveIndex >= 0 && currentMoveIndex < egData.length ? egData[currentMoveIndex] : null;
  updateEvalBar(egEntry?.centipawns ?? 0, egEntry?.mate_in ?? null);

  // Annotation
  renderAnnotation(move);

  // Highlight move in table + scroll WITHIN the moves container (not the page)
  document.querySelectorAll('#moveTableBody tr').forEach((tr) => {
    tr.classList.remove('current-move');
  });
  if (currentMoveIndex >= 0) {
    const rowIdx = Math.floor(currentMoveIndex / 2);
    const rows = document.querySelectorAll('#moveTableBody tr');
    if (rows[rowIdx]) {
      rows[rowIdx].classList.add('current-move');
      // Scroll only the inner scroll container, not the whole page
      const scrollEl = document.querySelector('.move-list-scroll');
      if (scrollEl) {
        const row = rows[rowIdx];
        const rowTop = row.offsetTop;
        const rowH = row.offsetHeight;
        const scrollTop = scrollEl.scrollTop;
        const scrollH = scrollEl.clientHeight;
        if (rowTop < scrollTop + 20) {
          scrollEl.scrollTop = rowTop - 20;
        } else if (rowTop + rowH > scrollTop + scrollH - 20) {
          scrollEl.scrollTop = rowTop + rowH - scrollH + 20;
        }
      }
    }
  }
}

function renderAnnotation(move) {
  const card = document.getElementById('annotationCard');
  if (!move) { card.style.display = 'none'; return; }
  card.style.display = 'block';
  const badge = document.getElementById('annotationBadge');
  const text = document.getElementById('annotationText');
  const pv = document.getElementById('pvLine');
  badge.className = 'annotation-badge cls-badge cls-' + move.classification;
  badge.textContent = clsLabel(move.classification, move.symbol);

  // Format Coach text if it contains "The coach says:"
  let annText = move.annotation || '';
  text.textContent = '';
  if (annText.includes('The coach says:')) {
    annText = annText.replace('The coach says:', '');
    const strongEl = document.createElement('strong');
    strongEl.textContent = 'The coach says:';
    text.appendChild(strongEl);
    text.appendChild(document.createTextNode(annText));
  } else {
    text.textContent = annText;
  }

  pv.textContent = move.pv && move.pv.length ? 'Best line: ' + move.pv.slice(0, 6).join(' ') : '';

  // Slide-in animation for the coach
  card.style.animation = 'none';
  card.offsetHeight; // trigger reflow
  card.style.animation = 'slideInCoach 0.4s cubic-bezier(0.175, 0.885, 0.32, 1.275) forwards';
}

function clsLabel(cls, sym) {
  const map = {
    brilliant: '✨ Brilliant', best: '✓ Best', excellent: '! Excellent', good: 'Good',
    inaccuracy: '?! Inaccuracy', mistake: '? Mistake', blunder: '?? Blunder', book: '📖 Book', forced: '→ Forced'
  };
  return map[cls] || cls;
}

// ── Stats ──────────────────────────────────────────────────────────────────
function renderStats(ws, bs) {
  // Accuracy gauges
  renderGauge('gaugeWhite', ws.accuracy, ws.accuracy_color || '#7c6af7');
  renderGauge('gaugeBlack', bs.accuracy, bs.accuracy_color || '#7c6af7');
  document.getElementById('accWhiteVal').textContent = ws.accuracy.toFixed(1) + '%';
  document.getElementById('accBlackVal').textContent = bs.accuracy.toFixed(1) + '%';
  document.getElementById('accWhiteLabel').textContent = ws.accuracy_label || '';
  document.getElementById('accBlackLabel').textContent = bs.accuracy_label || '';

  // Quality bars
  renderQualityBars('qualityBarsWhite', ws, '♔ White');
  renderQualityBars('qualityBarsBlack', bs, '♚ Black');

  // Rating
  document.getElementById('ratingRow').innerHTML = `
    <div class="rating-block">
      <div class="rb-player">♔ White</div>
      <div class="rb-rating">${ws.estimated_rating}</div>
      <div class="rb-range">${ws.rating_low}–${ws.rating_high}</div>
      <div class="rb-label">${ws.rating_label || ''}</div>
    </div>
    <div class="rating-block">
      <div class="rb-player">♚ Black</div>
      <div class="rb-rating">${bs.estimated_rating}</div>
      <div class="rb-range">${bs.rating_low}–${bs.rating_high}</div>
      <div class="rb-label">${bs.rating_label || ''}</div>
    </div>`;

  // Key stats
  document.getElementById('keyStatsTable').innerHTML = `
    <tr><td>White Avg CP Loss</td><td>${ws.average_centipawn_loss}</td></tr>
    <tr><td>Black Avg CP Loss</td><td>${bs.average_centipawn_loss}</td></tr>
    <tr><td>White Blunders</td><td style="color:var(--red)">${ws.move_counts.blunder}</td></tr>
    <tr><td>Black Blunders</td><td style="color:var(--red)">${bs.move_counts.blunder}</td></tr>
    <tr><td>White Best Moves</td><td style="color:var(--green)">${ws.move_counts.best}</td></tr>
    <tr><td>Black Best Moves</td><td style="color:var(--green)">${bs.move_counts.best}</td></tr>
    <tr><td>White Moves</td><td>${ws.total_moves}</td></tr>
    <tr><td>Black Moves</td><td>${bs.total_moves}</td></tr>`;
}

function renderGauge(canvasId, value, color) {
  const canvas = document.getElementById(canvasId);
  const ctx = canvas.getContext('2d');
  const cx = 65, cy = 65, r = 52, lw = 10;
  ctx.clearRect(0, 0, 130, 130);
  // Track
  ctx.beginPath(); ctx.arc(cx, cy, r, Math.PI * 0.75, Math.PI * 2.25);
  ctx.strokeStyle = 'rgba(255,255,255,0.08)'; ctx.lineWidth = lw; ctx.lineCap = 'round'; ctx.stroke();
  // Fill
  const pct = value / 100;
  const end = Math.PI * 0.75 + pct * Math.PI * 1.5;
  ctx.beginPath(); ctx.arc(cx, cy, r, Math.PI * 0.75, end);
  ctx.strokeStyle = color; ctx.lineWidth = lw; ctx.lineCap = 'round'; ctx.stroke();
}

const QUALITY_ORDER = ['brilliant', 'best', 'excellent', 'good', 'inaccuracy', 'mistake', 'blunder'];
const QUALITY_COLORS = { brilliant: '#a89ef9', best: '#22c55e', excellent: '#84cc16', good: '#3b82f6', inaccuracy: '#eab308', mistake: '#f97316', blunder: '#ef4444' };

function renderQualityBars(containerId, stats, label) {
  const el = document.getElementById(containerId);
  const mc = stats.move_counts;
  const total = stats.total_moves || 1;
  el.innerHTML = `<div style="font-size:.75rem;font-weight:600;color:var(--text2);margin-bottom:6px">${label}</div>` +
    QUALITY_ORDER.map(k => {
      const n = mc[k] || 0; if (!n) return '';
      const pct = Math.round(n / total * 100);
      return `<div class="qb-row">
        <div class="qb-label" style="color:${QUALITY_COLORS[k]}">${k}</div>
        <div class="qb-track"><div class="qb-fill" style="width:${pct}%;background:${QUALITY_COLORS[k]}"></div></div>
        <div class="qb-count">${n}</div>
      </div>`;
    }).join('');
}

// ── Eval Graph ─────────────────────────────────────────────────────────────
function renderEvalGraph(evalGraph, moves) {
  const ctx = document.getElementById('evalChart').getContext('2d');
  if (evalChartInstance) evalChartInstance.destroy();

  const labels = evalGraph.map(e => {
    const mn = e.move_number;
    return e.color === 'white' ? mn + '.' : mn + '…';
  });
  const data = evalGraph.map(e => {
    if (e.mate_in !== null && e.mate_in !== undefined) return e.mate_in > 0 ? 1000 : -1000;
    return Math.max(-800, Math.min(800, e.centipawns || 0));
  });

  const pointColors = moves.map(m => {
    return QUALITY_COLORS[m.classification] || '#5c6478';
  });

  evalChartInstance = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [{
        data,
        borderColor: 'rgba(124,106,247,0.6)',
        backgroundColor: (ctx2) => {
          const g = ctx2.chart.ctx.createLinearGradient(0, 0, 0, 200);
          g.addColorStop(0, 'rgba(124,106,247,0.3)');
          g.addColorStop(1, 'rgba(124,106,247,0)');
          return g;
        },
        borderWidth: 2,
        pointRadius: 5,
        pointBackgroundColor: pointColors,
        pointBorderColor: 'transparent',
        tension: 0.3,
        fill: true,
      }]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: ctx2 => {
              const mv = moves[ctx2.dataIndex];
              const v = ctx2.parsed.y;
              const evalStr = Math.abs(v) >= 900 ? 'Mate' : (v >= 0 ? '+' : '') + (v / 100).toFixed(2);
              return `${mv?.move_san || ''} — ${evalStr} (${mv?.classification || ''})`;
            }
          }
        }
      },
      scales: {
        x: {
          ticks: {
            color: '#5c6478', font: { size: 10 }, maxRotation: 0,
            callback: (v, i) => i % 5 === 0 ? labels[i] : ''
          },
          grid: { color: 'rgba(255,255,255,0.04)' },
        },
        y: {
          ticks: {
            color: '#5c6478', font: { size: 11 },
            callback: v => v >= 900 ? 'Mate' : v <= -900 ? '-Mate' : (v >= 0 ? '+' : '') + (v / 100).toFixed(1)
          },
          grid: { color: 'rgba(255,255,255,0.06)' },
          min: -850, max: 850,
        }
      },
      onClick: (evt, els) => {
        if (els.length) { jumpToMove(els[0].index); }
      }
    }
  });
}

// ── Critical Moments ───────────────────────────────────────────────────────
function renderCriticalMoments(moments) {
  const sec = document.getElementById('momentsSection');
  const grid = document.getElementById('momentsGrid');
  if (!moments || !moments.length) { sec.style.display = 'none'; return; }
  sec.style.display = 'block';
  grid.innerHTML = moments.slice(0, 12).map(m => `
    <div class="moment-card type-${m.type}" onclick="jumpToMove(${m.move_index})">
      <div class="moment-title">${m.title}</div>
      <div class="moment-desc">${m.description}</div>
      <div class="moment-meta">Move ${m.move_number} · ${m.color === 'white' ? '♔ White' : '♚ Black'}${m.swing ? ' · Δ' + (m.swing / 100).toFixed(1) + ' pawns' : ''}</div>
    </div>`).join('');
}

// ── Toast ──────────────────────────────────────────────────────────────────
function showToast(msg) {
  document.getElementById('toastMsg').textContent = msg;
  document.getElementById('errorToast').style.display = 'flex';
  setTimeout(hideToast, 5000);
}
function hideToast() { document.getElementById('errorToast').style.display = 'none'; }

// ── Keyboard navigation ────────────────────────────────────────────────────
document.addEventListener('keydown', e => {
  if (!analysisData) return;
  if (e.key === 'ArrowRight' || e.key === 'ArrowDown') nextMove();
  if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') prevMove();
  if (e.key === 'Home') goToStart();
  if (e.key === 'End') goToEnd();
  if (e.key === ' ') { e.preventDefault(); toggleAutoPlay(); }
});

// ── Enter key on URL input ─────────────────────────────────────────────────
document.getElementById('urlInput').addEventListener('keydown', e => {
  if (e.key === 'Enter') startAnalysis();
});
