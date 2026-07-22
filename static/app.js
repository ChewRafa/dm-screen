// ==================== DICE ROLLER ====================

let rollHistory = [];

async function rollDice(dice) {
  const count = parseInt(document.getElementById('dice-count').value) || 1;
  const mod = parseInt(document.getElementById('dice-mod').value) || 0;

  try {
    const res = await fetch('/combat/roll', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dice, count })
    });
    const data = await res.json();

    const total = data.total + mod;
    document.getElementById('dice-total').textContent = total;
    document.getElementById('dice-detail').textContent =
      `${count}${dice}: [${data.rolls.join(', ')}]${mod !== 0 ? ` + ${mod}` : ''}`;

    const entry = {
      dice,
      count,
      rolls: data.rolls,
      rawTotal: data.total,
      mod,
      total,
      time: new Date().toLocaleTimeString()
    };
    rollHistory.unshift(entry);
    renderHistory();
  } catch (e) {
    document.getElementById('dice-total').textContent = 'Error!';
  }
}

function renderHistory() {
  const el = document.getElementById('roll-history');
  if (rollHistory.length === 0) {
    el.innerHTML = '<p><em>No rolls yet</em></p>';
    return;
  }
  el.innerHTML = rollHistory.map(r =>
    `<div><strong>${r.time}</strong> ${r.count}${r.dice} → <strong>${r.total}</strong> <small>(${r.rolls.join(', ')}${r.mod !== 0 ? ` + ${r.mod}` : ''})</small></div>`
  ).join('');
}

// ==================== THEME TOGGLE ====================

(function initTheme() {
  const saved = localStorage.getItem('theme');
  if (saved) {
    document.documentElement.setAttribute('data-theme', saved);
    updateThemeIcon(saved);
  }
})();

function toggleTheme() {
  const html = document.documentElement;
  const current = html.getAttribute('data-theme') || 'light';
  const next = current === 'dark' ? 'light' : 'dark';
  html.setAttribute('data-theme', next);
  localStorage.setItem('theme', next);
  updateThemeIcon(next);
}

function updateThemeIcon(theme) {
  const btn = document.getElementById('theme-toggle');
  if (btn) btn.textContent = theme === 'dark' ? '☀️' : '🌙';
}

document.addEventListener('DOMContentLoaded', function() {
  const btn = document.getElementById('theme-toggle');
  if (btn) btn.addEventListener('click', toggleTheme);
});

function clearHistory() {
  rollHistory = [];
  renderHistory();
}

// ==================== INITIATIVE TRACKER ====================

let combatants = [];
let currentTurnIndex = 0;
let turnCount = 1;

function addCombatant() {
  const name = document.getElementById('init-name').value.trim();
  const init = parseInt(document.getElementById('init-roll').value) || 0;
  const hp = parseInt(document.getElementById('init-hp').value) || 1;

  if (!name) return;

  combatants.push({ name, init, hp, maxHp: hp });
  combatants.sort((a, b) => b.init - a.init || 0);
  currentTurnIndex = 0;
  turnCount = 1;
  renderInitiative();

  document.getElementById('init-name').value = '';
  document.getElementById('init-roll').value = '10';
  document.getElementById('init-hp').value = '1';
  document.getElementById('init-name').focus();
}

function renderInitiative() {
  const el = document.getElementById('initiative-list');

  if (combatants.length === 0) {
    el.innerHTML = '<p><em>No combatants. Add some to start tracking initiative.</em></p>';
    return;
  }

  const header = `<div class="grid" style="font-weight:bold;padding:0.25rem 0.5rem;">
    <span>#</span><span>Name</span><span>Init</span><span>HP</span><span></span>
  </div>`;

  const rows = combatants.map((c, i) => {
    const isActive = i === currentTurnIndex;
    return `<div class="combatant-row ${isActive ? 'active-turn' : ''}">
      <span class="init-order">${i + 1}</span>
      <span class="name"><strong>${c.name}</strong>${isActive ? ' ← Current' : ''}</span>
      <span>${c.init}</span>
      <span class="hp">
        <input type="number" value="${c.hp}" min="0" style="width:4rem;padding:0.2rem;"
               onchange="updateHp(${i}, this.value)" title="Update HP">
        / ${c.maxHp}
      </span>
      <button class="secondary outline" style="padding:0.2rem 0.5rem;" onclick="removeCombatant(${i})">✕</button>
    </div>`;
  }).join('');

  el.innerHTML = header + rows +
    `<p><small>Turn ${turnCount} — Round ${Math.floor((turnCount - 1) / combatants.length) + 1}</small></p>`;
}

function nextTurn() {
  if (combatants.length === 0) return;
  currentTurnIndex = (currentTurnIndex + 1) % combatants.length;
  turnCount++;
  renderInitiative();
}

function updateHp(index, value) {
  const hp = parseInt(value) || 0;
  combatants[index].hp = Math.max(0, hp);
  renderInitiative();
}

function removeCombatant(index) {
  combatants.splice(index, 1);
  if (index < currentTurnIndex) {
    currentTurnIndex--;
  } else if (currentTurnIndex >= combatants.length && combatants.length > 0) {
    currentTurnIndex = 0;
  }
  renderInitiative();
}

function resetInitiative() {
  combatants = [];
  currentTurnIndex = 0;
  turnCount = 1;
  renderInitiative();
}

function rollAllInitiative() {
  if (combatants.length === 0) return;
  combatants.forEach(c => {
    c.init = Math.floor(Math.random() * 20) + 1;
  });
  combatants.sort((a, b) => b.init - a.init || 0);
  currentTurnIndex = 0;
  turnCount = 1;
  renderInitiative();
}
