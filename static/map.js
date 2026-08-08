let mapState = {
  id: 0,
  gridSize: 50,
  width: 0,
  height: 0,
  imagePath: '',
};

let tokens = [];
let placementMode = null;
let selectedTokenIds = new Set();
let dragging = null;

function isReadOnly() {
  return document.body.dataset.readOnly === 'true';
}

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || null;
}

function hexToRgba(hex, alpha) {
  const h = (hex || '').replace('#', '');
  if (h.length !== 6) return null;
  const r = parseInt(h.substring(0, 2), 16);
  const g = parseInt(h.substring(2, 4), 16);
  const b = parseInt(h.substring(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function initMap() {
  const img = document.getElementById('map-image');
  mapState.id = parseInt(img.dataset.mapId);
  mapState.gridSize = parseInt(img.dataset.grid);
  mapState.width = parseInt(img.dataset.width) || img.naturalWidth;
  mapState.height = parseInt(img.dataset.height) || img.naturalHeight;
  mapState.imagePath = img.src;

  if (!isReadOnly()) {
    document.getElementById('npc-list').addEventListener('click', function (e) {
      const item = e.target.closest('.npc-item');
      if (item) {
        setNpcPlacement(parseInt(item.dataset.npcId), item.dataset.npcName);
      }
    });
  }

  drawGrid();
  loadTokens();

  if (isReadOnly()) {
    const evtSource = new EventSource(`/maps/${mapState.id}/events`);
    evtSource.addEventListener('token-update', function () {
      loadTokens();
    });
  }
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
  ctx.strokeStyle = cssVar('--c-grid') || 'rgba(128,128,128,0.35)';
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
        <div class="token-list-item ${selectedTokenIds.has(t.id) ? 'selected' : ''}" data-token-id="${t.id}">
          <span class="token-dot" style="background:${t.color};"></span>
          <span>${escHtml(t.label || t.npc_name || 'Unnamed')}</span>
          <button type="button" class="token-list-remove" data-token-id="${t.id}" title="Remove token">✕</button>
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
  el.style.zIndex = t.z_index || 10;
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

  if (selectedTokenIds.has(t.id)) {
    el.style.outline = '3px solid #fff';
    const glow = hexToRgba(cssVar('--c-gold') || '#c9a24b', 0.55) || 'rgba(51,136,255,0.6)';
    el.style.boxShadow = `0 0 0 5px ${glow}`;
  }

  if (!isReadOnly()) {
    el.addEventListener('mousedown', function (e) {
      e.preventDefault();
      if (placementMode) return;
      startDrag(t.id, e);
    });

    el.addEventListener('dblclick', function () {
      editToken(t.id);
    });

    el.addEventListener('contextmenu', function (e) {
      e.preventDefault();
      e.stopPropagation();
      showContextMenu(e.clientX, e.clientY, t.id);
    });
  }

  layer.appendChild(el);
}

function setNpcPlacement(npcId, npcName) {
  document.getElementById('new-token-label').value = npcName;
  document.getElementById('new-token-color').value = '#3388ff';
  document.getElementById('new-token-shape').value = 'circle';
  document.getElementById('new-token-size').value = '1';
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
    data.label = document.getElementById('new-token-label').value.trim() || placementMode.npcName;
    data.color = document.getElementById('new-token-color').value;
    data.shape = document.getElementById('new-token-shape').value;
    data.size = parseInt(document.getElementById('new-token-size').value);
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
  const primaryToken = tokens.find(t => t.id === tokenId);
  if (!primaryToken) return;

  if (!selectedTokenIds.has(tokenId)) {
    selectedTokenIds.clear();
    selectedTokenIds.add(tokenId);
    renderAllTokens();
  }

  const dragTokens = tokens.filter(t => selectedTokenIds.has(t.id));
  const startPositions = {};
  dragTokens.forEach(t => {
    startPositions[t.id] = { gx: t.grid_x, gy: t.grid_y };
  });

  dragging = {
    tokenId,
    offsetX: e.clientX - rect.left - primaryToken.grid_x * mapState.gridSize * getScale(),
    offsetY: e.clientY - rect.top - primaryToken.grid_y * mapState.gridSize * getScale(),
    lastGx: primaryToken.grid_x,
    lastGy: primaryToken.grid_y,
    dragTokens,
    startPositions,
  };

  dragTokens.forEach(t => {
    const el = document.getElementById('token-' + t.id);
    if (el) {
      el.style.zIndex = 100;
      el.style.opacity = '0.8';
      el.style.cursor = 'grabbing';
    }
  });

  showDragHighlight(primaryToken);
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

  const primaryToken = tokens.find(t => t.id === dragging.tokenId);
  if (!primaryToken) return;

  const start = dragging.startPositions[dragging.tokenId];
  const dgx = gx - start.gx;
  const dgy = gy - start.gy;

  dragging.dragTokens.forEach(t => {
    const s = dragging.startPositions[t.id];
    const nx = Math.max(0, s.gx + dgx);
    const ny = Math.max(0, s.gy + dgy);
    t.grid_x = nx;
    t.grid_y = ny;
    const el = document.getElementById('token-' + t.id);
    if (el) {
      const sc = getScale();
      const gs = mapState.gridSize * sc;
      el.style.left = (nx * gs) + 'px';
      el.style.top = (ny * gs) + 'px';
    }
  });

  moveDragHighlight(gx, gy, primaryToken.size);
}

function endDrag() {
  if (!dragging) return;
  document.removeEventListener('mousemove', onDrag);
  document.removeEventListener('mouseup', endDrag);

  dragging.dragTokens.forEach(t => {
    const start = dragging.startPositions[t.id];
    if (t.grid_x !== start.gx || t.grid_y !== start.gy) {
      fetch(`/maps/${mapState.id}/tokens/${t.id}/update`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ grid_x: t.grid_x, grid_y: t.grid_y }),
      });
    }
    const el = document.getElementById('token-' + t.id);
    if (el) {
      el.style.zIndex = t.z_index || 10;
      el.style.opacity = '1';
      el.style.cursor = 'grab';
    }
  });

  hideDragHighlight();
  dragging = null;
}

function showDragHighlight(token) {
  const hl = document.getElementById('drag-highlight');
  if (!hl) return;
  const s = getScale();
  const gs = mapState.gridSize * s;
  const sz = Math.max(token.size, 0.5);
  hl.style.display = 'block';
  hl.style.width = (sz * gs) + 'px';
  hl.style.height = (sz * gs) + 'px';
  hl.style.left = (token.grid_x * gs) + 'px';
  hl.style.top = (token.grid_y * gs) + 'px';
  hl.style.borderColor = token.color;
}

function moveDragHighlight(gx, gy, size) {
  const hl = document.getElementById('drag-highlight');
  if (!hl) return;
  const s = getScale();
  const gs = mapState.gridSize * s;
  hl.style.left = (gx * gs) + 'px';
  hl.style.top = (gy * gs) + 'px';
}

function hideDragHighlight() {
  const hl = document.getElementById('drag-highlight');
  if (hl) hl.style.display = 'none';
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
      selectToken(id, e.ctrlKey || e.metaKey);
    }
    return;
  }

  if (placementMode) return;
  if (!e.target.closest('.map-token')) {
    deselectToken();
  }
});

function selectToken(id, addToSelection) {
  if (addToSelection) {
    if (selectedTokenIds.has(id)) {
      selectedTokenIds.delete(id);
    } else {
      selectedTokenIds.add(id);
    }
  } else {
    selectedTokenIds.clear();
    selectedTokenIds.add(id);
  }
  renderAllTokens();
}

function deselectToken() {
  selectedTokenIds.clear();
  renderAllTokens();
}

function editToken(id) {
  const token = tokens.find(t => t.id === id);
  if (!token) return;
  document.getElementById('edit-token-label').value = token.label || token.npc_name || '';
  document.getElementById('edit-token-color').value = token.color || '#3388ff';
  document.getElementById('edit-token-shape').value = token.shape || 'circle';
  document.getElementById('edit-token-size').value = String(token.size || 1);
  document.getElementById('edit-token-gx').value = token.grid_x;
  document.getElementById('edit-token-gy').value = token.grid_y;
  document.getElementById('token-edit-modal').style.display = 'flex';
  document.getElementById('token-edit-modal').dataset.tokenId = id;
}

const tokenEditSave = document.getElementById('token-edit-save');
if (tokenEditSave) {
  tokenEditSave.addEventListener('click', function () {
    const id = parseInt(document.getElementById('token-edit-modal').dataset.tokenId);
    const token = tokens.find(t => t.id === id);
    if (!token) return;
    const data = {
      label: document.getElementById('edit-token-label').value.trim() || 'Token',
      color: document.getElementById('edit-token-color').value,
      shape: document.getElementById('edit-token-shape').value,
      size: parseInt(document.getElementById('edit-token-size').value),
      grid_x: parseInt(document.getElementById('edit-token-gx').value) || 0,
      grid_y: parseInt(document.getElementById('edit-token-gy').value) || 0,
    };
    fetch(`/maps/${mapState.id}/tokens/${id}/update`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    })
      .then(r => r.json())
      .then(updated => {
        Object.assign(token, updated);
        renderAllTokens();
        document.getElementById('token-edit-modal').style.display = 'none';
      });
  });
}

const tokenEditCancel = document.getElementById('token-edit-cancel');
if (tokenEditCancel) {
  tokenEditCancel.addEventListener('click', function () {
    document.getElementById('token-edit-modal').style.display = 'none';
  });
}

const placeNewBtn = document.getElementById('place-new-btn');
if (placeNewBtn) {
  placeNewBtn.addEventListener('click', setNewTokenPlacement);
}

const clearPlacementBtn = document.getElementById('clear-placement');
if (clearPlacementBtn) {
  clearPlacementBtn.addEventListener('click', cancelPlacement);
}

function deleteToken(id) {
  if (!confirm('Delete this token?')) return;
  fetch(`/maps/${mapState.id}/tokens/${id}/delete`, { method: 'POST' })
    .then(() => {
      tokens = tokens.filter(t => t.id !== id);
      selectedTokenIds.delete(id);
      renderAllTokens();
    });
}

// ==================== CONTEXT MENU ====================

let contextTokenId = null;

function showContextMenu(x, y, tokenId) {
  contextTokenId = tokenId;
  const menu = document.getElementById('token-context-menu');
  if (!menu) return;
  menu.style.display = 'block';
  menu.style.left = x + 'px';
  menu.style.top = y + 'px';
  selectToken(tokenId);
}

function hideContextMenu() {
  const menu = document.getElementById('token-context-menu');
  if (menu) menu.style.display = 'none';
  contextTokenId = null;
}

document.addEventListener('click', function (e) {
  const menu = document.getElementById('token-context-menu');
  if (menu && menu.style.display === 'block' && !e.target.closest('.context-menu')) {
    hideContextMenu();
  }
});

document.addEventListener('click', function (e) {
  const item = e.target.closest('.context-menu-item');
  if (!item) return;
  const action = item.dataset.action;
  const id = contextTokenId;
  if (id == null) return;
  hideContextMenu();
  if (action === 'edit') {
    editToken(id);
  } else if (action === 'delete') {
    deleteToken(id);
  } else if (action === 'bring-front') {
    bringToFront(id);
  } else if (action === 'send-back') {
    sendToBack(id);
  }
});

// ==================== Z-ORDER ====================

function bringToFront(tokenId) {
  const token = tokens.find(t => t.id === tokenId);
  if (!token) return;
  const maxZ = tokens.reduce((m, t) => Math.max(m, t.z_index || 0), 0);
  const newZ = maxZ + 1;
  fetch(`/maps/${mapState.id}/tokens/${tokenId}/update`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ z_index: newZ }),
  })
    .then(r => r.json())
    .then(updated => {
      Object.assign(token, updated);
      renderAllTokens();
    });
}

function sendToBack(tokenId) {
  const token = tokens.find(t => t.id === tokenId);
  if (!token) return;
  const minZ = tokens.reduce((m, t) => Math.min(m, t.z_index || 0), 0);
  const newZ = minZ - 1;
  fetch(`/maps/${mapState.id}/tokens/${tokenId}/update`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ z_index: newZ }),
  })
    .then(r => r.json())
    .then(updated => {
      Object.assign(token, updated);
      renderAllTokens();
    });
}

window.addEventListener('resize', function () {
  drawGrid();
  renderAllTokens();
});

document.addEventListener('dm:themechange', function () {
  drawGrid();
  renderAllTokens();
});