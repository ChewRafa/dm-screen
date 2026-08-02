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
  const saved = localStorage.getItem('theme') || 'dark';
  document.documentElement.setAttribute('data-theme', saved);
  updateThemeIcon(saved);
})();

function toggleTheme() {
  const html = document.documentElement;
  const current = html.getAttribute('data-theme') || 'dark';
  const next = current === 'dark' ? 'light' : 'dark';
  html.setAttribute('data-theme', next);
  localStorage.setItem('theme', next);
  updateThemeIcon(next);
}

function updateThemeIcon(theme) {
  const btn = document.getElementById('theme-toggle');
  if (!btn) return;
  btn.innerHTML = theme === 'dark'
    ? '<svg aria-hidden="true"><use href="#i-sun"/></svg>'
    : '<svg aria-hidden="true"><use href="#i-moon"/></svg>';
}

document.addEventListener('DOMContentLoaded', function() {
  const btn = document.getElementById('theme-toggle');
  if (btn) btn.addEventListener('click', toggleTheme);
});

// ==================== TOASTS ====================

window.toastState = function () {
  return {
    toasts: [],
    init() {
      const seed = window.__FLASHES__ || [];
      seed.forEach(t => this.push(t.message, t.type, null));
      window.__FLASHES__ = [];
      document.addEventListener('dm:toast', (e) => {
        const d = e.detail || {};
        this.push(d.message, d.type, d.timeout);
      });
    },
    icon(type) {
      if (type === 'error') return 'i-alert';
      if (type === 'info') return 'i-info';
      return 'i-check';
    },
    push(message, type = 'success', timeout = 4000) {
      if (!message) return;
      const id = Date.now() + Math.random();
      this.toasts.push({ id, message, type: type === 'error' ? 'error' : (type === 'info' ? 'info' : 'success') });
      if (timeout) setTimeout(() => this.remove(id), timeout);
      return id;
    },
    remove(id) {
      this.toasts = this.toasts.filter(t => t.id !== id);
    },
  };
};

// Programmatic toast from anywhere (maps, combat, HTMX responses)
window.pushToast = function (message, type = 'success', timeout) {
  document.dispatchEvent(new CustomEvent('dm:toast', {
    detail: { message, type, timeout },
  }));
};

// Legacy flash fallback: if any .flash-* rendered on page, surface as toasts
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('.flash-success, .flash-error, .flash-info').forEach(function (el) {
    const type = el.classList.contains('flash-error') ? 'error' : (el.classList.contains('flash-info') ? 'info' : 'success');
    window.pushToast(el.textContent.trim(), type);
    el.remove();
  });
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

// ==================== REFERENCE SEARCH AUTOCOMPLETE ====================

(function initSearchAutocomplete() {
  const widget = document.getElementById('search-widget');
  const input = document.getElementById('search-input');
  const dropdown = document.getElementById('search-dropdown');
  if (!widget || !input || !dropdown) return;

  let debounceTimer = null;
  let currentController = null;
  let items = [];
  let activeIndex = -1;
  let query = '';

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function escapedToken(t) {
    return t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function highlight(name, tokens) {
    let escaped = escapeHtml(name);
    tokens.filter(Boolean).forEach(t => {
      const re = new RegExp('(' + escapedToken(t) + ')', 'gi');
      escaped = escaped.replace(re, '<mark>$1</mark>');
    });
    return escaped;
  }

  function setExpanded(expanded) {
    input.setAttribute('aria-expanded', expanded ? 'true' : 'false');
    if (!expanded) input.setAttribute('aria-activedescendant', '');
  }

  function markActive() {
    const rows = dropdown.querySelectorAll('.search-dropdown-item');
    rows.forEach((row, i) => {
      const isActive = i === activeIndex;
      row.classList.toggle('active', isActive);
      row.setAttribute('aria-selected', isActive ? 'true' : 'false');
    });
    input.setAttribute('aria-activedescendant', activeIndex >= 0 ? 'search-opt-' + activeIndex : '');
  }

  function closeDropdown() {
    dropdown.hidden = true;
    dropdown.innerHTML = '';
    items = [];
    activeIndex = -1;
    setExpanded(false);
  }

  function renderLoading() {
    dropdown.innerHTML = '<li class="search-dropdown-loading" role="presentation"><small>Searching&hellip;</small></li>';
    dropdown.hidden = false;
    setExpanded(true);
  }

  function renderDropdown(results) {
    dropdown.innerHTML = '';
    activeIndex = -1;

    if (results.length === 0) {
      const empty = document.createElement('li');
      empty.className = 'search-dropdown-empty';
      empty.setAttribute('role', 'presentation');
      empty.innerHTML = '<small>No matches for &ldquo;' + escapeHtml(query) + '&rdquo;. Try a different term.</small>';
      dropdown.appendChild(empty);
    } else {
      results.forEach((r, i) => {
        const li = document.createElement('li');
        li.className = 'search-dropdown-item';
        li.setAttribute('role', 'option');
        li.setAttribute('id', 'search-opt-' + i);
        li.setAttribute('aria-selected', 'false');
        li.innerHTML = `
          <a href="${escapeHtml(r.url)}">
            <span class="search-dropdown-name">${highlight(r.name, input.value.toLowerCase().split(/\s+/))}</span>
            <span class="search-dropdown-subtitle">${escapeHtml(r.subtitle)}</span>
            <span class="search-dropdown-badge">${escapeHtml(r.label)}</span>
          </a>`;
        li.addEventListener('mousedown', (e) => {
          e.preventDefault();
          window.location.href = r.url;
        });
        dropdown.appendChild(li);
      });
    }

    const footer = document.createElement('li');
    footer.className = 'search-dropdown-footer';
    footer.setAttribute('role', 'presentation');
    const viewAll = document.createElement('a');
    viewAll.href = '/reference/search?q=' + encodeURIComponent(query);
    viewAll.textContent = results.length > 0 ? 'View all results' : 'Search reference data';
    footer.appendChild(viewAll);
    const camp = document.createElement('a');
    camp.href = '/search?q=' + encodeURIComponent(query);
    camp.textContent = 'Search campaigns & NPCs';
    footer.appendChild(camp);
    dropdown.appendChild(footer);

    dropdown.hidden = false;
    setExpanded(true);
  }

  function runSearch(q) {
    q = q.trim();
    if (q.length < 2) {
      closeDropdown();
      return;
    }
    query = q;
    if (currentController) currentController.abort();
    currentController = new AbortController();
    renderLoading();
    fetch('/api/search?q=' + encodeURIComponent(q), { signal: currentController.signal })
      .then(res => {
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
      })
      .then(data => {
        items = data.results || [];
        renderDropdown(items);
      })
      .catch((err) => {
        if (err.name === 'AbortError') return;
        console.error('Search autocomplete failed:', err);
        dropdown.innerHTML = '<li class="search-dropdown-error" role="presentation"><small>Search failed. Try again.</small></li>';
        dropdown.hidden = false;
      });
  }

  input.addEventListener('input', () => {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => runSearch(input.value), 200);
  });

  // Fired when the native clear button is used on type="search"
  input.addEventListener('search', () => {
    if (!input.value) {
      clearTimeout(debounceTimer);
      closeDropdown();
    }
  });

  input.addEventListener('keydown', (e) => {
    const count = items.length;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (dropdown.hidden || count === 0) return;
      activeIndex = Math.min(activeIndex + 1, count - 1);
      markActive();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (dropdown.hidden || count === 0) return;
      activeIndex = Math.max(activeIndex - 1, -1);
      markActive();
    } else if (e.key === 'Enter') {
      const q = input.value.trim();
      if (activeIndex >= 0 && items[activeIndex]) {
        e.preventDefault();
        window.location.href = items[activeIndex].url;
      } else if (q.length >= 2) {
        e.preventDefault();
        window.location.href = '/reference/search?q=' + encodeURIComponent(q);
      }
      // otherwise fall through to the form submit
    } else if (e.key === 'Escape') {
      if (!dropdown.hidden) {
        e.preventDefault();
        closeDropdown();
      }
    }
  });

  // Close when focus leaves the widget (allow a beat for mousedown navigation)
  widget.addEventListener('focusout', (e) => {
    if (widget.contains(e.relatedTarget)) return;
    setTimeout(closeDropdown, 120);
  });

  document.addEventListener('click', (e) => {
    if (!e.target.closest('#search-widget')) {
      closeDropdown();
    }
  });

  // Shortcuts: Ctrl/Cmd+K, or "/" when not typing elsewhere, focuses search
  document.addEventListener('keydown', (e) => {
    const tag = document.activeElement && document.activeElement.tagName;
    const typing = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      input.focus();
      input.select();
    } else if (e.key === '/' && !typing) {
      e.preventDefault();
      input.focus();
      input.select();
    }
  });
})();

