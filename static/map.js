let mapState = {
  id: 0,
  gridSize: 50,
  width: 0,
  height: 0,
  imagePath: '',
};

let tokens = [];
let placementMode = null;
let selectedTokenId = null;
let dragging = null;

function initMap() {
  const img = document.getElementById('map-image');
  mapState.id = parseInt(img.dataset.mapId);
  mapState.gridSize = parseInt(img.dataset.grid);
  mapState.width = parseInt(img.dataset.width) || img.naturalWidth;
  mapState.height = parseInt(img.dataset.height) || img.naturalHeight;
  mapState.imagePath = img.src;

  document.getElementById('npc-list').addEventListener('click', function (e) {
    const item = e.target.closest('.npc-item');
    if (item) {
      setNpcPlacement(parseInt(item.dataset.npcId), item.dataset.npcName);
    }
  });

  drawGrid();
  loadTokens();
}

function drawGrid() {
  const canvas = document.getElementById('map-grid');
  const img = document.getElementById('map-image');
  const gs = mapState.gridSize;

  const displayW = img.clientWidth;
  const displayH = img.clientHeight;
  const scale = displayW / mapState.width;

  canvas.width = displayW;
  canvas.height = displayH;
  canvas.style.width = displayW + 'px';
  canvas.style.height = displayH + 'px';

  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = 'rgba(128,128,128,0.35)';
  ctx.lineWidth = 1;

  const scaledGs = gs * scale;
  for (let x = 0; x <= canvas.width; x += scaledGs) {
    ctx.beginPath();
    ctx.moveTo(x + 0.5, 0);
    ctx.lineTo(x + 0.5, canvas.height);
    ctx.stroke();
  }
  for (let y = 0; y <= canvas.height; y += scaledGs) {
    ctx.beginPath();
    ctx.moveTo(0, y + 0.5);
    ctx.lineTo(canvas.width, y + 0.5);
    ctx.stroke();
  }
}

function getScale() {
  const img = document.getElementById('map-image');
  return img.clientWidth / mapState.width;
}

function pixelToGrid(px, py) {
  const s = getScale();
  const gs = mapState.gridSize * s;
  return {
    gx: Math.max(0, Math.floor(px / gs)),
    gy: Math.max(0, Math.floor(py / gs)),
  };
}

function loadTokens() {
  fetch(`/maps/${mapState.id}/tokens`)
    .then(r => r.json())
    .then(data => {
      tokens = data.map(t => ({
        ...t,
        npc_name: t.npc_name || t.label || '',
      }));
      renderAllTokens();
    });
}

function renderAllTokens() {
  const layer = document.getElementById('tokens-layer');
  const list = document.getElementById('map-token-list');
  layer.innerHTML = '';

  if (list) {
    if (tokens.length === 0) {
      list.innerHTML = '<p><small><em>No tokens placed yet.</em></small></p>';
    } else {
      list.innerHTML = tokens.map(t => `
        <div class="token-list-item ${selectedTokenId === t.id ? 'selected' : ''}" data-token-id="${t.id}">
          <span class="token-dot" style="background:${t.color};width:12px;height:12px;display:inline-block;border-radius:50%;"></span>
          <span>${escHtml(t.label || t.npc_name || 'Unnamed')}</span>
          <button class="secondary outline" style="padding:0.1rem 0.3rem;margin-left:auto;" data-token-id="${t.id}">✕</button>
        </div>
      `).join('');
    }
  }

  tokens.forEach(t => renderToken(t));
}

function escHtml(s) {
  const d = document.createElement('div');
  d.textContent = s;
  return d.innerHTML;
}

function renderToken(t) {
  const layer = document.getElementById('tokens-layer');
  const existing = document.getElementById(`token-${t.id}`);
  if (existing) existing.remove();

  const s = getScale();
  const gs = mapState.gridSize * s;
  const sz = Math.max(t.size, 0.5);
  const px = t.grid_x * gs;
  const py = t.grid_y * gs;
  const w = sz * gs;
  const h = sz * gs;

  const el = document.createElement('div');
  el.id = `token-${t.id}`;
  el.className = `map-token shape-${t.shape}`;
  el.style.left = px + 'px';
  el.style.top = py + 'px';
  el.style.width = w + 'px';
  el.style.height = h + 'px';
  el.style.background = t.color;
  el.style.position = 'absolute';
  el.style.zIndex = 10;
  el.style.cursor = 'grab';
  el.style.display = 'flex';
  el.style.alignItems = 'center';
  el.style.justifyContent = 'center';
  el.style.color = '#fff';
  el.style.fontSize = Math.max(10, Math.min(w * 0.25, 20)) + 'px';
  el.style.fontWeight = 'bold';
  el.style.textShadow = '1px 1px 2px rgba(0,0,0,0.7)';
  el.style.overflow = 'hidden';
  el.style.boxSizing = 'border-box';
  el.style.border = '2px solid rgba(255,255,255,0.6)';
  el.style.userSelect = 'none';
  el.textContent = t.label || t.npc_name || '';

  if (t.shape === 'circle') el.style.borderRadius = '50%';
  else if (t.shape === 'diamond') el.style.clipPath = 'polygon(50% 0%, 100% 50%, 50% 100%, 0% 50%)';

  el.addEventListener('mousedown', function (e) {
    e.preventDefault();
    if (placementMode) return;
    startDrag(t.id, e);
  });

  el.addEventListener('dblclick', function () {
    editToken(t.id);
  });

  layer.appendChild(el);
}

function setNpcPlacement(npcId, npcName) {
  placementMode = { type: 'npc', npcId, npcName };
  document.getElementById('clear-placement').style.display = 'block';
  document.getElementById('place-new-btn').textContent = 'Place: ' + npcName;
  document.getElementById('place-new-btn').style.background = '#3388ff';
  setupMapClick();
}

function setNewTokenPlacement() {
  const label = document.getElementById('new-token-label').value.trim() || 'Token';
  const color = document.getElementById('new-token-color').value;
  const shape = document.getElementById('new-token-shape').value;
  const size = parseInt(document.getElementById('new-token-size').value);
  placementMode = { type: 'new', label, color, shape, size };
  document.getElementById('clear-placement').style.display = 'block';
  document.getElementById('place-new-btn').textContent = 'Click map to place';
  document.getElementById('place-new-btn').style.background = color;
  setupMapClick();
}

function cancelPlacement() {
  placementMode = null;
  document.getElementById('clear-placement').style.display = 'none';
  document.getElementById('place-new-btn').textContent = 'Click map to place';
  document.getElementById('place-new-btn').style.background = '';
  removeMapClick();
}

function setupMapClick() {
  const container = document.getElementById('map-container');
  container.style.cursor = 'crosshair';
  container.removeEventListener('click', onMapClick);
  container.addEventListener('click', onMapClick);
}

function removeMapClick() {
  const container = document.getElementById('map-container');
  container.style.cursor = '';
  container.removeEventListener('click', onMapClick);
}

function onMapClick(e) {
  if (!placementMode) return;
  if (e.target.closest('.map-token')) return;

  const container = document.getElementById('map-container');
  const rect = container.getBoundingClientRect();
  const px = e.clientX - rect.left;
  const py = e.clientY - rect.top;
  const { gx, gy } = pixelToGrid(px, py);

  const data = {
    map_id: mapState.id,
    grid_x: gx,
    grid_y: gy,
  };

  if (placementMode.type === 'npc') {
    data.npc_id = placementMode.npcId;
    data.label = placementMode.npcName;
    data.color = '#3388ff';
    data.shape = 'circle';
    data.size = 1;
  } else {
    data.npc_id = null;
    data.label = placementMode.label;
    data.color = placementMode.color;
    data.shape = placementMode.shape;
    data.size = placementMode.size;
  }

  fetch(`/maps/${mapState.id}/tokens`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
    .then(r => r.json())
    .then(token => {
      tokens.push(token);
      renderAllTokens();
      cancelPlacement();
    });
}

function startDrag(tokenId, e) {
  const rect = document.getElementById('map-container').getBoundingClientRect();
  const token = tokens.find(t => t.id === tokenId);
  if (!token) return;

  selectedTokenId = tokenId;
  dragging = {
    tokenId,
    offsetX: e.clientX - rect.left - token.grid_x * mapState.gridSize * getScale(),
    offsetY: e.clientY - rect.top - token.grid_y * mapState.gridSize * getScale(),
    lastGx: token.grid_x,
    lastGy: token.grid_y,
  };

  const el = document.getElementById('token-' + tokenId);
  if (el) {
    el.style.zIndex = 100;
    el.style.opacity = '0.8';
    el.style.cursor = 'grabbing';
  }

  document.addEventListener('mousemove', onDrag);
  document.addEventListener('mouseup', endDrag);
}

function onDrag(e) {
  if (!dragging) return;
  const container = document.getElementById('map-container');
  const rect = container.getBoundingClientRect();
  const px = e.clientX - rect.left - dragging.offsetX;
  const py = e.clientY - rect.top - dragging.offsetY;
  const { gx, gy } = pixelToGrid(px, py);

  const token = tokens.find(t => t.id === dragging.tokenId);
  if (token) {
    token.grid_x = gx;
    token.grid_y = gy;
    const el = document.getElementById('token-' + token.id);
    if (el) {
      const s = getScale();
      const gs = mapState.gridSize * s;
      el.style.left = (gx * gs) + 'px';
      el.style.top = (gy * gs) + 'px';
    }
  }
}

function endDrag() {
  if (!dragging) return;
  document.removeEventListener('mousemove', onDrag);
  document.removeEventListener('mouseup', endDrag);

  const token = tokens.find(t => t.id === dragging.tokenId);
  if (token) {
    if (token.grid_x !== dragging.lastGx || token.grid_y !== dragging.lastGy) {
      fetch(`/maps/${mapState.id}/tokens/${token.id}/update`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ grid_x: token.grid_x, grid_y: token.grid_y }),
      });
    }
    const el = document.getElementById('token-' + token.id);
    if (el) {
      el.style.zIndex = 10;
      el.style.opacity = '1';
      el.style.cursor = 'grab';
    }
  }
  dragging = null;
}

document.addEventListener('click', function (e) {
  const list = document.getElementById('map-token-list');
  if (!list) return;

  const item = e.target.closest('.token-list-item');
  if (item) {
    const id = parseInt(item.dataset.tokenId);
    if (e.target.tagName === 'BUTTON') {
      deleteToken(id);
    } else {
      selectToken(id);
    }
    return;
  }

  if (!e.target.closest('.map-token')) {
    deselectToken();
  }
});

function selectToken(id) {
  selectedTokenId = id;
  document.querySelectorAll('.token-list-item').forEach(el => el.classList.remove('selected'));
  const item = document.querySelector(`.token-list-item[data-token-id="${id}"]`);
  if (item) item.classList.add('selected');
  document.querySelectorAll('.map-token').forEach(el => el.style.outline = 'none');
  const tokenEl = document.getElementById('token-' + id);
  if (tokenEl) tokenEl.style.outline = '3px solid #fff';
}

function deselectToken() {
  selectedTokenId = null;
  document.querySelectorAll('.token-list-item').forEach(el => el.classList.remove('selected'));
  document.querySelectorAll('.map-token').forEach(el => el.style.outline = 'none');
}

function editToken(id) {
  const token = tokens.find(t => t.id === id);
  if (!token) return;
  const newLabel = prompt('Token label:', token.label || token.npc_name || '');
  if (newLabel === null) return;
  fetch(`/maps/${mapState.id}/tokens/${id}/update`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ label: newLabel }),
  })
    .then(r => r.json())
    .then(updated => {
      Object.assign(token, updated);
      renderAllTokens();
    });
}

function deleteToken(id) {
  if (!confirm('Delete this token?')) return;
  fetch(`/maps/${mapState.id}/tokens/${id}/delete`, { method: 'POST' })
    .then(() => {
      tokens = tokens.filter(t => t.id !== id);
      if (selectedTokenId === id) selectedTokenId = null;
      renderAllTokens();
    });
}

window.addEventListener('resize', function () {
  drawGrid();
  renderAllTokens();
});