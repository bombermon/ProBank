(function () {
  const ACTIONS = {
    initiative_summary: {
      label: 'Сформировать сводку',
      description: 'Краткая сводка по инициативе с бюджетом, эффектом, рисками и проблемными местами.'
    },
    project_summary: {
      label: 'Сформировать сводку',
      description: 'Управленческая сводка по проекту: состояние, отклонения, риски и зоны внимания.'
    },
    output_summary: {
      label: 'Сформировать сводку',
      description: 'Резюме материалов, решений, поручений и важных изменений по выходу.'
    },
    structure_remarks: {
      label: 'Структурировать замечания',
      description: 'Сгруппировать замечания, убрать дубли, подготовить сводку и черновик ответа.'
    },
    compare_versions: {
      label: 'Сравнить версии',
      description: 'Показать изменения по срокам, бюджету, эффекту и рискам.'
    },
    draft_assignments: {
      label: 'Подготовить поручения',
      description: 'Сделать черновик поручений по решению коллегиального органа.'
    },
    explain_analytics: {
      label: 'Объяснить аналитику',
      description: 'Подготовить управленческий комментарий по дашборду и проблемным зонам.'
    }
  };

  function ready(fn) {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', fn, { once: true });
      return;
    }
    fn();
  }

  ready(function () {
    const root = document.getElementById('pb-ai-panel');
    const overlay = document.getElementById('pb-ai-overlay');
    const launcher = document.getElementById('pb-ai-launcher');
    if (!root || !overlay || !launcher) return;

    const statusEl = document.getElementById('pb-ai-status');
    const contextEl = document.getElementById('pb-ai-context');
    const subtitleEl = document.getElementById('pb-ai-context-subtitle');
    const selectedEl = document.getElementById('pb-ai-selected-action');
    const actionListEl = document.getElementById('pb-ai-actions');
    const helperEl = document.getElementById('pb-ai-helper');
    const runBtn = document.getElementById('pb-ai-run');
    const resultWrap = document.getElementById('pb-ai-result-wrap');
    const resultEl = document.getElementById('pb-ai-result');
    const resultNoticeEl = document.getElementById('pb-ai-result-notice');
    const copyBtn = document.getElementById('pb-ai-copy');
    const draftBtn = document.getElementById('pb-ai-draft');
    const closeBtns = document.querySelectorAll('[data-pb-ai-close]');
    const draftWrap = document.getElementById('pb-ai-draft-wrap');
    const draftBuffer = document.getElementById('pb-ai-draft-buffer');
    const draftMeta = document.getElementById('pb-ai-draft-meta');

    const state = {
      actionKey: null,
      lastText: '',
      lastNotice: '',
      statusLoaded: false
    };

    function currentConfig() {
      const config = window.probankAssistantConfig || {};
      return {
        contextType: config.contextType || null,
        contextId: config.contextId || null,
        title: config.title || 'Ассистент ProBank',
        subtitle: config.subtitle || 'Внутренний помощник для управленческих сценариев.',
        actions: Array.isArray(config.actions) ? config.actions.filter((key) => ACTIONS[key]) : [],
        draftTargets: config.draftTargets || {}
      };
    }

    function setHelper(text, tone) {
      helperEl.textContent = text || '';
      helperEl.dataset.tone = tone || 'slate';
      helperEl.classList.toggle('hidden', !text);
    }

    function setStatus(text) {
      statusEl.textContent = text || 'Проверка локального AI-контура...';
    }

    async function loadStatus(force) {
      if (state.statusLoaded && !force) return;
      setStatus('Проверка локального AI-контура...');
      try {
        const response = await fetch('/api/ai/status');
        const payload = await response.json();
        const suffix = payload.model ? ' (' + payload.model + ')' : '';
        setStatus((payload.message || 'Статус AI не получен.') + suffix);
        state.statusLoaded = true;
      } catch (error) {
        setStatus('Не удалось проверить локальный AI-контур: ' + error);
      }
    }

    function renderContext() {
      const config = currentConfig();
      contextEl.textContent = config.title;
      subtitleEl.textContent = config.subtitle;
    }

    function renderActions() {
      const config = currentConfig();
      actionListEl.innerHTML = '';
      if (!config.actions.length) {
        state.actionKey = null;
        selectedEl.textContent = 'Действие не выбрано';
        runBtn.disabled = true;
        setHelper(
          'Ассистент уже встроен в систему и работает в карточках инициатив, проектов, выходов и на экране аналитики.',
          'slate'
        );
        return;
      }

      if (!state.actionKey || !config.actions.includes(state.actionKey)) {
        state.actionKey = config.actions[0];
      }

      config.actions.forEach((key) => {
        const info = ACTIONS[key];
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'pb-ai-action' + (state.actionKey === key ? ' is-active' : '');
        button.dataset.action = key;
        button.innerHTML =
          '<span class="pb-ai-action-title"></span>' +
          '<span class="pb-ai-action-text"></span>';
        button.querySelector('.pb-ai-action-title').textContent = info.label;
        button.querySelector('.pb-ai-action-text').textContent = info.description;
        button.addEventListener('click', function () {
          state.actionKey = key;
          renderActions();
          setHelper('', 'slate');
        });
        actionListEl.appendChild(button);
      });

      selectedEl.textContent = ACTIONS[state.actionKey].label;
      runBtn.disabled = false;
      if (!helperEl.textContent) {
        setHelper(ACTIONS[state.actionKey].description, 'slate');
      }
    }

    function openPanel(preferredAction) {
      if (preferredAction && ACTIONS[preferredAction]) {
        state.actionKey = preferredAction;
      }
      root.classList.add('is-open');
      overlay.classList.add('is-open');
      document.body.classList.add('pb-ai-open');
      renderContext();
      renderActions();
      loadStatus(false);
    }

    function closePanel() {
      root.classList.remove('is-open');
      overlay.classList.remove('is-open');
      document.body.classList.remove('pb-ai-open');
    }

    function renderResult(markdown, notice) {
      state.lastText = markdown || '';
      state.lastNotice = notice || '';
      resultWrap.classList.remove('hidden');
      resultNoticeEl.textContent = notice || '';
      if (window.renderAiMarkdown) {
        window.renderAiMarkdown(resultEl, markdown || '');
      } else {
        resultEl.textContent = markdown || '';
      }
      copyBtn.disabled = !state.lastText;
      draftBtn.disabled = !state.lastText;
    }

    function clearResult() {
      state.lastText = '';
      state.lastNotice = '';
      resultEl.innerHTML = '';
      resultNoticeEl.textContent = '';
      resultWrap.classList.add('hidden');
      copyBtn.disabled = true;
      draftBtn.disabled = true;
    }

    function analyticsFilters() {
      return Object.fromEntries(new URLSearchParams(window.location.search).entries());
    }

    async function runAction() {
      const config = currentConfig();
      if (!config.contextType || !state.actionKey) {
        setHelper('Для этой страницы сценарии ассистента пока не настроены.', 'amber');
        return;
      }
      runBtn.disabled = true;
      setHelper('Ассистент готовит черновик...', 'bank');
      clearResult();
      draftWrap.classList.add('hidden');
      draftMeta.textContent = '';
      try {
        const response = await fetch('/api/assistant/run', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            context_type: config.contextType,
            context_id: config.contextId,
            action: state.actionKey,
            filters: config.contextType === 'analytics' ? analyticsFilters() : {}
          })
        });
        const payload = await response.json().catch(() => ({}));
        if (!response.ok || payload.error) {
          setHelper(payload.error || 'Не удалось получить ответ ассистента.', 'red');
          return;
        }
        setStatus((payload.meta && payload.meta.message) || statusEl.textContent);
        renderResult(payload.text || '', payload.notice || '');
        setHelper('Черновик сформирован. Проверьте результат перед использованием.', 'emerald');
      } catch (error) {
        setHelper('Ошибка сети: ' + error, 'red');
      } finally {
        runBtn.disabled = false;
      }
    }

    async function copyResult() {
      if (!state.lastText) return;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(state.lastText);
          setHelper('Черновик скопирован в буфер обмена.', 'emerald');
          return;
        }
      } catch (error) {
        setHelper('Не удалось скопировать результат: ' + error, 'red');
        return;
      }
      setHelper('Буфер обмена в этом окружении недоступен.', 'amber');
    }

    function useAsDraft() {
      if (!state.lastText) return;
      const config = currentConfig();
      const target = config.draftTargets[state.actionKey];
      let inserted = false;

      if (target && target.selector) {
        const field = document.querySelector(target.selector);
        if (field) {
          field.value = state.lastText;
          field.dispatchEvent(new Event('input', { bubbles: true }));
          field.dispatchEvent(new Event('change', { bubbles: true }));
          field.focus();
          inserted = true;
          draftMeta.textContent = 'Черновик перенесен в поле карточки: ' + (target.label || 'целевое поле');
        }
      }

      draftBuffer.value = state.lastText;
      draftWrap.classList.remove('hidden');
      if (!inserted) {
        draftMeta.textContent = 'Черновик сохранен в буфере ассистента для дальнейшего переноса.';
      }
      setHelper(inserted ? 'Черновик помещен в поле карточки.' : 'Черновик помещен в буфер ассистента.', 'emerald');
    }

    launcher.addEventListener('click', function () {
      openPanel(null);
    });
    document.querySelectorAll('[data-pb-assistant-open]').forEach((button) => {
      button.addEventListener('click', function () {
        openPanel(button.dataset.pbAssistantAction || null);
      });
    });
    overlay.addEventListener('click', closePanel);
    closeBtns.forEach((button) => button.addEventListener('click', closePanel));
    runBtn.addEventListener('click', runAction);
    copyBtn.addEventListener('click', copyResult);
    draftBtn.addEventListener('click', useAsDraft);
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && root.classList.contains('is-open')) {
        closePanel();
      }
    });

    renderContext();
    renderActions();
    loadStatus(false);
  });
})();
