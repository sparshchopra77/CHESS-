/* board.js — Canvas chess board renderer */

const PIECE_UNICODE = {
  K: '♔', Q: '♕', R: '♖', B: '♗', N: '♘', P: '♙',
  k: '♚', q: '♛', r: '♜', b: '♝', n: '♞', p: '♟'
};

const COLORS = {
  light: '#f0d9b5', dark: '#b58863',
  highlight: 'rgba(124,106,247,0.45)',
  lastMoveLight: 'rgba(124,106,247,0.25)',
  lastMoveDark: 'rgba(124,106,247,0.35)',
  bestArrow: 'rgba(34,197,94,0.8)',
  playedArrow: 'rgba(124,106,247,0.7)'
};

let boardFlipped = false;

function sqToFile(sq) { return sq % 8; }
function sqToRank(sq) { return Math.floor(sq / 8); }

function getSquareXY(sq, size) {
  let file = sqToFile(sq);
  let rank = sqToRank(sq);
  if (boardFlipped) { file = 7 - file; rank = 7 - rank; }
  const x = file * size;
  const y = (7 - rank) * size;
  return { x, y };
}

function drawBoard(canvas, fen, lastMoveUci = '', size = 480) {
  const ctx = canvas.getContext('2d');
  const sq = size / 8;
  ctx.clearRect(0, 0, size, size);

  // Draw squares
  for (let r = 0; r < 8; r++) {
    for (let f = 0; f < 8; f++) {
      const isLight = (r + f) % 2 === 0;
      ctx.fillStyle = isLight ? COLORS.light : COLORS.dark;
      ctx.fillRect(f * sq, r * sq, sq, sq);
    }
  }

  // Highlight last move
  if (lastMoveUci && lastMoveUci.length >= 4) {
    const from = uciToSq(lastMoveUci.slice(0, 2));
    const to = uciToSq(lastMoveUci.slice(2, 4));
    for (const s of [from, to]) {
      const { x, y } = getSquareXY(s, sq);
      const isLight = (sqToFile(s) + sqToRank(s)) % 2 === 0;
      ctx.fillStyle = isLight ? COLORS.lastMoveLight : COLORS.lastMoveDark;
      ctx.fillRect(x, y, sq, sq);
    }
  }

  // Rank/file labels
  ctx.font = `bold ${sq * 0.18}px Inter`;
  for (let i = 0; i < 8; i++) {
    const rank = boardFlipped ? i + 1 : 8 - i;
    const file = boardFlipped ? String.fromCharCode(104 - i) : String.fromCharCode(97 + i);
    const isLightRank = (i) % 2 === 0;
    ctx.fillStyle = isLightRank ? COLORS.dark : COLORS.light;
    ctx.fillText(rank, 3, i * sq + sq * 0.22);
    ctx.fillStyle = ((7 - i) + 7) % 2 === 0 ? COLORS.dark : COLORS.light;
    ctx.fillText(file, i * sq + sq * 0.78, size - 3);
  }

  // Draw pieces
  const rows = fen.split(' ')[0].split('/');
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.font = `${sq * 0.78}px serif`;
  for (let r = 0; r < 8; r++) {
    let f = 0;
    for (const ch of rows[r]) {
      if (/\d/.test(ch)) { f += parseInt(ch); continue; }
      const rank = 7 - r;
      const sqIdx = rank * 8 + f;
      const { x, y } = getSquareXY(sqIdx, sq);
      // Shadow for visibility
      ctx.shadowColor = 'rgba(0,0,0,0.6)';
      ctx.shadowBlur = 3;
      ctx.fillStyle = ch === ch.toUpperCase() ? '#fff' : '#1a1a1a';
      ctx.fillText(PIECE_UNICODE[ch] || '', x + sq / 2, y + sq / 2 + 1);
      ctx.shadowBlur = 0;
      f++;
    }
  }
  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';
}

function drawArrow(canvas, fromUci, toUci, color, size = 480) {
  if (!fromUci || !toUci) return;
  const ctx = canvas.getContext('2d');
  const sq = size / 8;
  const from = uciToSq(fromUci);
  const to = uciToSq(toUci);
  const { x: fx, y: fy } = getSquareXY(from, sq);
  const { x: tx, y: ty } = getSquareXY(to, sq);
  const cx = fx + sq / 2, cy = fy + sq / 2;
  const ex = tx + sq / 2, ey = ty + sq / 2;
  const angle = Math.atan2(ey - cy, ex - cx);
  const head = sq * 0.42;
  const lw = sq * 0.22;

  ctx.shadowColor = 'rgba(0,0,0,0.55)';
  ctx.shadowBlur = 6;

  ctx.beginPath();
  ctx.moveTo(cx, cy);
  ctx.lineTo(ex - Math.cos(angle) * head * 0.55, ey - Math.sin(angle) * head * 0.55);
  ctx.strokeStyle = color;
  ctx.lineWidth = lw;
  ctx.lineCap = 'round';
  ctx.stroke();

  ctx.beginPath();
  ctx.moveTo(ex, ey);
  ctx.lineTo(ex - head * Math.cos(angle - 0.38), ey - head * Math.sin(angle - 0.38));
  ctx.lineTo(ex - head * Math.cos(angle + 0.38), ey - head * Math.sin(angle + 0.38));
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();

  ctx.shadowBlur = 0;
}


function clearArrows(canvas) {
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
}

function uciToSq(uci) {
  const f = uci.charCodeAt(0) - 97;
  const r = parseInt(uci[1]) - 1;
  return r * 8 + f;
}

function sqToUci(sq) {
  const f = sq % 8;
  const r = Math.floor(sq / 8);
  return String.fromCharCode(97 + f) + (r + 1);
}

function updateEvalBar(cp, mateIn) {
  const fillW = document.getElementById('evalFillW');
  const labelW = document.getElementById('evalLabelW');
  const labelB = document.getElementById('evalLabelB');
  if (!fillW) return;
  let pct = 50;
  let wText = '', bText = '';
  if (mateIn !== null && mateIn !== undefined) {
    pct = mateIn > 0 ? 95 : 5;
    wText = mateIn > 0 ? `M${mateIn}` : '';
    bText = mateIn < 0 ? `M${Math.abs(mateIn)}` : '';
  } else if (cp !== null && cp !== undefined) {
    pct = Math.min(95, Math.max(5, 50 + cp / 10));
    wText = cp >= 0 ? `+${(cp / 100).toFixed(1)}` : '';
    bText = cp < 0 ? `+${(-cp / 100).toFixed(1)}` : '';
  }
  fillW.style.height = pct + '%';
  labelW.textContent = wText;
  labelB.textContent = bText;
}
