// ==================== DICE ROLLER (Alpine) ====================

window.diceRoller = function () {
  return {
    count: 1,
    mod: 0,
    total: '—',
    detail: '',
    history: [],
    rolling: false,
    async roll(dice) {
      this.rolling = true;
      try {
        const res = await fetch('/combat/roll', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ dice, count: this.count })
        });
        const data = await res.json();
        if (data && data.error) throw new Error(data.error);

        const total = (data.total || 0) + this.mod;
        this.total = total;
        this.detail = `${this.count}${dice}: [${(data.rolls || []).join(', ')}]${this.mod !== 0 ? ` + ${this.mod}` : ''}`;
        this.history.unshift({
          time: new Date().toLocaleTimeString(),
          dice,
          count: this.count,
          rolls: data.rolls || [],
          mod: this.mod,
          total
        });
      } catch (e) {
        this.total = 'Error!';
        this.detail = e.message;
      } finally {
        this.rolling = false;
      }
    },
    clearHistory() {
      this.history = [];
    },
  };
};

// ==================== THEME TOGGLE ====================

const THEME_ICONS = {
  sun: '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>',
  moon: '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
};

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
  document.dispatchEvent(new CustomEvent('dm:themechange', { detail: { theme: next } }));
}

function updateThemeIcon(theme) {
  const btn = document.getElementById('theme-toggle');
  if (!btn) return;
  btn.innerHTML = theme === 'dark'
    ? THEME_ICONS.sun
    : THEME_ICONS.moon;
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

// ==================== CONFIRM DIALOG (Alpine) ====================

window.confirmDialog = function () {
  return {
    show: false,
    title: 'Are you sure?',
    message: '',
    confirmLabel: 'Confirm',
    _action: null,
    ask(detail) {
      this.title = (detail && detail.title) || 'Are you sure?';
      this.message = (detail && detail.message) || 'This cannot be undone.';
      this.confirmLabel = (detail && detail.confirmLabel) || (detail && detail.danger ? 'Delete' : 'Confirm');
      this._action = (detail && detail.action) || null;
      this.show = true;
    },
    ok() {
      const fn = this._action;
      this.show = false;
      this._action = null;
      if (typeof fn === 'function') fn();
    },
  };
};

// Helpers callable from server-rendered (possibly HTMX-swapped) markup.
window.dispatchConfirm = function (formId, title, message) {
  document.dispatchEvent(new CustomEvent('dm-confirm', {
    detail: {
      title: title || 'Are you sure?',
      message: message || 'This cannot be undone.',
      danger: true,
      action: function () {
        const f = document.getElementById(formId);
        if (f) f.requestSubmit();
      },
    },
  }));
};

window.escapeAttr = function (s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;');
};

// ==================== MAP EDIT MODAL (Alpine) ====================

window.mapEdit = function () {
  return {
    open: false,
    form: { id: null, name: '', grid_size: 50 },
    open(detail) {
      this.form = {
        id: detail.id,
        name: detail.name || '',
        grid_size: detail.grid_size || 50,
      };
      this.open = true;
    },
    submit() {
      if (!this.form.id) return;
      const url = '/maps/' + this.form.id + '/update';
      if (window.htmx) {
        htmx.ajax('POST', url, {
          target: '#map-card-' + this.form.id,
          values: { name: this.form.name, grid_size: this.form.grid_size },
          swap: 'outerHTML',
        });
      } else {
        const f = document.createElement('form');
        f.method = 'post';
        f.action = url;
        f.innerHTML =
          '<input name="name" value="' + window.escapeAttr(this.form.name) + '">' +
          '<input name="grid_size" value="' + Number(this.form.grid_size) + '">';
        document.body.appendChild(f);
        f.submit();
      }
      this.open = false;
    },
  };
};

// ==================== HTMX GLOBAL WIRING ====================

function activeIdFrom(el) {
  if (!el) return null;
  const direct = el.getAttribute && el.getAttribute('data-active-id');
  if (direct) return direct;
  const child = el.querySelector && el.querySelector('[data-active-id]');
  return child ? child.getAttribute('data-active-id') : null;
}

function markActiveLink(aside, id) {
  if (!aside || id == null) return;
  aside.querySelectorAll('nav a[data-id]').forEach(function (a) {
    a.classList.toggle('active', a.getAttribute('data-id') === String(id));
  });
}

function syncActiveSidebar(swappedEl) {
  if (!swappedEl || !swappedEl.id) return;
  if (swappedEl.id === 'campaign-detail' || swappedEl.id === 'npc-detail') {
    const container = swappedEl.closest('.with-sidebar');
    if (container) markActiveLink(container.querySelector('aside'), activeIdFrom(swappedEl));
  } else if (swappedEl.id === 'campaign-sidebar') {
    markActiveLink(swappedEl, activeIdFrom(document.getElementById('campaign-detail')));
  } else if (swappedEl.id === 'npc-sidebar') {
    markActiveLink(swappedEl, activeIdFrom(document.getElementById('npc-detail')));
  }
}

document.addEventListener('htmx:afterSwap', function (e) {
  const t = e.target;
  if (!t) return;
  if (window.Alpine) Alpine.initTree(t);
  syncActiveSidebar(t);
});

document.addEventListener('htmx:responseError', function (e) {
  const status = (e.detail && e.detail.xhr && e.detail.xhr.status) || 'error';
  window.pushToast('Request failed (' + status + '). Try again.', 'error');
});

// ==================== INITIATIVE TRACKER (Alpine) ====================

window.initiativeTracker = function (storageKey) {
  return {
    combatants: [],
    currentTurnIndex: 0,
    turnCount: 1,
    name: '',
    initRoll: 10,
    hp: 1,
    selectedCampaign: '',
    importing: false,
    availableNpcs: [],
    importStatus: '',
    storageKey: storageKey || '',
    init() {
      if (!this.storageKey) return;
      try {
        const raw = localStorage.getItem(this.storageKey);
        if (!raw) return;
        const saved = JSON.parse(raw);
        if (Array.isArray(saved.combatants)) this.combatants = saved.combatants;
        this.currentTurnIndex = Number(saved.currentTurnIndex) || 0;
        this.turnCount = Number(saved.turnCount) || 1;
      } catch (e) {
        console.warn('Could not restore initiative tracker state:', e);
      }
    },
    persist() {
      if (!this.storageKey) return;
      try {
        localStorage.setItem(this.storageKey, JSON.stringify({
          combatants: this.combatants,
          currentTurnIndex: this.currentTurnIndex,
          turnCount: this.turnCount,
        }));
      } catch (e) {
        console.warn('Could not save initiative tracker state:', e);
      }
    },
    add() {
      const name = this.name.trim();
      if (!name) return;
      this.combatants.push({
        name,
        init: parseInt(this.initRoll, 10) || 0,
        hp: parseInt(this.hp, 10) || 1,
        maxHp: parseInt(this.hp, 10) || 1,
      });
      this.combatants.sort((a, b) => b.init - a.init || 0);
      this.currentTurnIndex = 0;
      this.turnCount = 1;
      this.name = '';
      this.initRoll = 10;
      this.hp = 1;
      this.persist();
    },
    updateHp(i, value) {
      const hp = parseInt(value, 10) || 0;
      this.combatants[i].hp = Math.max(0, hp);
      this.persist();
    },
    remove(i) {
      this.combatants.splice(i, 1);
      if (i < this.currentTurnIndex) {
        this.currentTurnIndex--;
      } else if (this.currentTurnIndex >= this.combatants.length && this.combatants.length > 0) {
        this.currentTurnIndex = 0;
      }
      this.persist();
    },
    nextTurn() {
      if (this.combatants.length === 0) return;
      this.currentTurnIndex = (this.currentTurnIndex + 1) % this.combatants.length;
      this.turnCount++;
      this.persist();
    },
    reset() {
      this.combatants = [];
      this.currentTurnIndex = 0;
      this.turnCount = 1;
      this.persist();
    },
    rollAll() {
      if (this.combatants.length === 0) return;
      this.combatants.forEach(c => { c.init = Math.floor(Math.random() * 20) + 1; });
      this.combatants.sort((a, b) => b.init - a.init || 0);
      this.currentTurnIndex = 0;
      this.turnCount = 1;
      this.persist();
    },
    round() {
      return this.combatants.length ? Math.floor((this.turnCount - 1) / this.combatants.length) + 1 : 1;
    },
    loadNpcs(campaignId) {
      if (!campaignId) {
        this.availableNpcs = [];
        this.importStatus = '';
        return;
      }
      this.importing = true;
      this.importStatus = 'Loading...';
      fetch('/combat/npcs?campaign_id=' + campaignId)
        .then(r => r.json())
        .then(data => {
          this.availableNpcs = data || [];
          this.importStatus = this.availableNpcs.length + ' NPC' + (this.availableNpcs.length !== 1 ? 's' : '') + ' available to import';
        })
        .catch(() => {
          this.availableNpcs = [];
          this.importStatus = 'Failed to load NPCs';
        })
        .finally(() => { this.importing = false; });
    },
    importNpcs() {
      this.availableNpcs.forEach(n => {
        this.combatants.push({ name: n.name, init: 10, hp: n.hp, maxHp: n.hp });
      });
      this.combatants.sort((a, b) => b.init - a.init || 0);
      this.currentTurnIndex = 0;
      this.turnCount = 1;
      this.importStatus = 'Imported ' + this.availableNpcs.length + ' NPC' + (this.availableNpcs.length !== 1 ? 's' : '');
      this.persist();
    },
  };
};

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

