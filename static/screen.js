// ==================== DM SCREEN BOARD (Alpine) ====================

window.screenBoard = function (initialConfig, screenId) {
  return {
    config: initialConfig && Array.isArray(initialConfig.widgets)
      ? initialConfig
      : { version: 1, widgets: [] },
    screenId: screenId,
    editMode: false,
    addOpen: false,
    addView: 'types',
    quickrefFilter: '',
    tableFilter: '',
    pinQuery: '',
    pinResults: [],
    pinSearching: false,
    saving: false,
    saveStatus: 'Saved',
    _saveTimer: null,
    _searchTimer: null,
    dragId: null,

    get addTitle() {
      if (this.addView === 'quickref') return 'Quick Reference';
      if (this.addView === 'pinned') return 'Pinned References';
      if (this.addView === 'table') return 'Random Tables';
      return 'Add Widget';
    },

    _newId() {
      return 'w' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
    },

    _titles() {
      return {
        quick_reference: 'Quick Reference',
        pinned_reference: 'Pinned References',
        conditions: 'Conditions',
        initiative: 'Initiative',
        dice: 'Dice',
        random_table: 'Random Table',
        campaign: 'Campaign',
        notes: 'Session Notes',
      };
    },

    _spans() {
      return {
        quick_reference: 1,
        pinned_reference: 2,
        conditions: 1,
        initiative: 2,
        dice: 1,
        random_table: 1,
        campaign: 1,
        notes: 1,
      };
    },

    pickWidget(type) {
      if (type === 'quick_reference') {
        this.addView = 'quickref';
        return;
      }
      if (type === 'pinned_reference') {
        this.addView = 'pinned';
        return;
      }
      if (type === 'random_table') {
        this.addView = 'table';
        return;
      }
      this.addWidget(type, {}, null, null);
    },

    addWidget(type, settings, title, span) {
      const widget = {
        id: this._newId(),
        type: type,
        title: title || this._titles()[type] || type,
        span: span || this._spans()[type] || 1,
        settings: settings || {},
      };
      this.config.widgets.push(widget);
      this.addOpen = false;
      this.addView = 'types';
      this.saveAndRefresh();
    },

    removeWidget(id) {
      this.config.widgets = this.config.widgets.filter(w => w.id !== id);
      this.saveAndRefresh();
    },

    setSpan(id, span) {
      const widget = this.config.widgets.find(w => w.id === id);
      if (!widget) return;
      widget.span = span;
      this.saveAndRefresh();
    },

    moveWidgetBy(id, direction) {
      const index = this.config.widgets.findIndex(w => w.id === id);
      if (index < 0) return;
      const target = index + direction;
      if (target < 0 || target >= this.config.widgets.length) return;
      const [widget] = this.config.widgets.splice(index, 1);
      this.config.widgets.splice(target, 0, widget);
      this.saveAndRefresh();
    },

    onDragStart(event, id) {
      this.dragId = id;
      if (event.dataTransfer) {
        event.dataTransfer.effectAllowed = 'move';
        try { event.dataTransfer.setData('text/plain', id); } catch (e) { /* ignore */ }
      }
    },

    onDrop(event, targetId) {
      const sourceId = this.dragId || (event.dataTransfer && event.dataTransfer.getData('text/plain'));
      this.dragId = null;
      if (!sourceId || sourceId === targetId) return;
      const from = this.config.widgets.findIndex(w => w.id === sourceId);
      const to = this.config.widgets.findIndex(w => w.id === targetId);
      if (from < 0 || to < 0) return;
      const [widget] = this.config.widgets.splice(from, 1);
      this.config.widgets.splice(to, 0, widget);
      this.saveAndRefresh();
    },

    updateWidgetSettings(id, patch) {
      const widget = this.config.widgets.find(w => w.id === id);
      if (!widget) return;
      widget.settings = Object.assign({}, widget.settings, patch);
      this.saveDebounced();
    },

    removePin(id, index) {
      const widget = this.config.widgets.find(w => w.id === id);
      if (!widget || !Array.isArray(widget.settings.items)) return;
      widget.settings.items.splice(index, 1);
      this.saveAndRefresh();
    },

    setCampaign(id, value) {
      const widget = this.config.widgets.find(w => w.id === id);
      if (!widget) return;
      widget.settings = Object.assign({}, widget.settings, {
        campaign_id: value ? Number(value) : null,
      });
      this.saveAndRefresh();
    },

    saveDebounced() {
      this.saveStatus = 'Saving…';
      clearTimeout(this._saveTimer);
      this._saveTimer = setTimeout(() => this.save(), 650);
    },

    async save() {
      clearTimeout(this._saveTimer);
      this.saving = true;
      this.saveStatus = 'Saving…';
      try {
        const response = await fetch('/screen/config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ config: this.config }),
        });
        if (!response.ok) throw new Error('HTTP ' + response.status);
        this.saveStatus = 'Saved';
        return true;
      } catch (error) {
        console.error('Failed to save DM screen:', error);
        this.saveStatus = 'Save failed';
        return false;
      } finally {
        this.saving = false;
      }
    },

    async saveAndRefresh() {
      const ok = await this.save();
      if (ok) this.refreshBoard();
    },

    refreshBoard() {
      const board = document.getElementById('screen-board');
      if (window.htmx && board) {
        window.htmx.ajax('GET', '/screen/board', {
          target: '#screen-board',
          swap: 'innerHTML',
        });
      } else {
        window.location.reload();
      }
    },

    searchPins() {
      const query = this.pinQuery.trim();
      clearTimeout(this._searchTimer);
      if (query.length < 2) {
        this.pinResults = [];
        this.pinSearching = false;
        return;
      }
      this._searchTimer = setTimeout(async () => {
        this.pinSearching = true;
        try {
          const response = await fetch('/api/search?q=' + encodeURIComponent(query));
          if (!response.ok) throw new Error('HTTP ' + response.status);
          const data = await response.json();
          this.pinResults = data.results || [];
        } catch (error) {
          console.error('Failed to search references:', error);
          this.pinResults = [];
        } finally {
          this.pinSearching = false;
        }
      }, 180);
    },

    addPin(result) {
      const item = { entity_type: result.entity_type, entity_id: result.entity_id };
      let widget = this.config.widgets.find(w => w.type === 'pinned_reference');
      if (!widget) {
        this.addWidget('pinned_reference', { items: [item] }, 'Pinned References', 2);
        return;
      }
      const items = widget.settings.items || [];
      const exists = items.some(i => i.entity_type === item.entity_type && i.entity_id === item.entity_id);
      if (!exists) items.push(item);
      widget.settings.items = items;
      this.addOpen = false;
      this.addView = 'types';
      this.pinQuery = '';
      this.pinResults = [];
      this.saveAndRefresh();
    },

    addQuickRef(el) {
      const name = el.dataset.name;
      this.addWidget(
        'quick_reference',
        { source: el.dataset.source, category: el.dataset.category, sections: [name] },
        name,
        1
      );
    },

    addTable(el) {
      this.addWidget(
        'random_table',
        { kind: el.dataset.kind, ref_id: Number(el.dataset.id) },
        el.dataset.name,
        1
      );
    },

    reset() {
      const self = this;
      document.dispatchEvent(new CustomEvent('dm-confirm', {
        detail: {
          title: 'Reset this screen?',
          message: 'This restores the default widget layout and clears pinned references and notes.',
          danger: true,
          confirmLabel: 'Reset',
          action: function () {
            fetch('/screen/reset', { method: 'POST' })
              .then(response => response.json())
              .then(data => {
                if (data.ok) window.location.reload();
              })
              .catch(error => console.error('Failed to reset screen:', error));
          },
        },
      }));
    },
  };
};

// ==================== RANDOM TABLE / NAME GENERATOR (Alpine) ====================

window.randomTable = function (data) {
  return {
    data: data || {},
    result: '',
    option: '',

    init() {
      if (this.data.kind === 'names' && Array.isArray(this.data.options) && this.data.options.length) {
        this.option = this.data.options[0].option;
      }
    },

    cellText(cell) {
      if (cell === null || cell === undefined) return '';
      if (typeof cell === 'string' || typeof cell === 'number') return String(cell);
      if (typeof cell === 'object') {
        return cell.entry || cell.name || cell.value || cell.text || JSON.stringify(cell);
      }
      return String(cell);
    },

    roll() {
      if (!this.data || !this.data.available) return;
      if (this.data.kind === 'names') {
        this.result = this.rollName();
        return;
      }
      const rows = this.data.rows || [];
      if (!rows.length) {
        this.result = 'No rows available.';
        return;
      }
      const row = rows[Math.floor(Math.random() * rows.length)];
      const labels = this.data.labels || [];
      this.result = row.map((cell, index) => {
        const text = this.cellText(cell);
        return labels[index] ? labels[index] + ': ' + text : text;
      }).join(' · ');
    },

    rollName() {
      const options = this.data.options || [];
      const option = options.find(o => o.option === this.option) || options[0];
      if (!option) return 'No name table available.';
      const table = option.table || [];
      if (!table.length) return 'No names available.';
      const expression = String(option.diceExpression || '').toLowerCase();
      const match = expression.match(/d(\d+)/);
      let row = null;
      if (match) {
        const max = parseInt(match[1], 10);
        const value = Math.floor(Math.random() * max) + 1;
        row = table.find(entry => value >= (entry.min || 0) && value <= (entry.max || 0));
      }
      if (!row) row = table[Math.floor(Math.random() * table.length)];
      return this.cellText(row.result);
    },
  };
};
