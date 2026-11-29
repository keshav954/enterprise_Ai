/**
 * Enterprise AI Employee — Atlas UI Controller
 * Architecture:
 * - Dashboard first, assistant on demand
 * - Token stored in sessionStorage only; display only last 4 chars
 * - Dynamic data loading for tools, models, knowledge stats, workflows, and sessions
 * - DOMPurify sanitization for AI output; strict text escaping elsewhere
 * - Accessible, responsive, zero emojis, clean SVG icons
 */

document.addEventListener('DOMContentLoaded', () => {
  // --- State ---
  const state = {
    apiKey: sessionStorage.getItem('enterprise_ai_api_key') || '',
    currentScreen: 'home',
    sessionId: getOrGenerateSessionId(),
    model: 'Gemini',
    toolsCount: 0,
    tools: [],
    kbStats: { documents_count: 0, chunks_count: 0 },
    workflows: {},
    pendingApprovalsCount: 0,
    sessions: [],
    isAdmin: false,
    theme: localStorage.getItem('atlas_theme') || 'light'
  };

  // --- DOM Elements: Topbar & Shell ---
  const brandLink = document.getElementById('brand-link');
  const navTabs = document.querySelectorAll('.nav-pill');
  const navApprovalsBadge = document.getElementById('nav-approvals-badge');
  const globalSearchInput = document.getElementById('global-search-input');
  const statusDot = document.getElementById('status-dot');
  const statusText = document.getElementById('status-text');
  const btnThemeToggle = document.getElementById('btn-theme-toggle');
  const btnUserAvatar = document.getElementById('btn-user-avatar');
  const userKeySnippet = document.getElementById('user-key-snippet');
  const toastContainer = document.getElementById('toast-container');

  // --- DOM Elements: Modal ---
  const apiKeyPromptModal = document.getElementById('api-key-prompt-modal');
  const promptApiKeyInput = document.getElementById('prompt-api-key-input');
  const btnSavePromptKey = document.getElementById('btn-save-prompt-key');
  const btnCloseApiKeyPrompt = document.getElementById('btn-close-api-key-prompt');
  const btnCancelApiKey = document.getElementById('btn-cancel-api-key');
  const btnToggleKeyVisibility = document.getElementById('btn-toggle-key-visibility');
  const modalApiKeyError = document.getElementById('modal-api-key-error');

  // --- DOM Elements: Home Screen ---
  const homePromptInput = document.getElementById('home-prompt-input');
  const btnHomeStart = document.getElementById('btn-home-start');
  const homeChips = document.querySelectorAll('.chip-button');
  const homeApprovalBadge = document.getElementById('home-approval-badge');
  const homeApprovalEmpty = document.getElementById('home-approval-empty');
  const homeApprovalPreview = document.getElementById('home-approval-preview');
  const homePreviewTaskId = document.getElementById('home-preview-task-id');
  const homePreviewDescription = document.getElementById('home-preview-description');
  const btnHomeReviewAction = document.getElementById('btn-home-review-action');
  const btnHomeViewAllApprovals = document.getElementById('btn-home-view-all-approvals');
  const btnHomeViewLibrary = document.getElementById('btn-home-view-library');
  const homeKbRing = document.getElementById('home-kb-ring');
  const homeKbDocCount = document.getElementById('home-kb-doc-count');
  const homeKbChunkCount = document.getElementById('home-kb-chunk-count');
  const homeKbStatus = document.getElementById('home-kb-status');
  const homeActivityList = document.getElementById('home-activity-list');
  const homeActivityCount = document.getElementById('home-activity-count');
  const homeUsageModel = document.getElementById('home-usage-model');
  const homeUsageTools = document.getElementById('home-usage-tools');
  const homeUsageWorkflows = document.getElementById('home-usage-workflows');
  const homeUsageEnv = document.getElementById('home-usage-env');

  // --- Initialize Application ---
  init();

  function init() {
    applyTheme(state.theme);
    updateKeyDisplay();
    bindShellEvents();
    bindHomeEvents();
    checkInitialAuth();
    loadDashboardData();
  }

  // --- Auth & API Helpers ---
  function getOrGenerateSessionId() {
    return 'session-' + Math.random().toString(36).substring(2, 9) + '-' + Date.now().toString(36);
  }

  function getApiKey() {
    return state.apiKey;
  }

  function setApiKey(key) {
    state.apiKey = (key || '').trim();
    if (state.apiKey) {
      sessionStorage.setItem('enterprise_ai_api_key', state.apiKey);
    } else {
      sessionStorage.removeItem('enterprise_ai_api_key');
    }
    updateKeyDisplay();
  }

  function updateKeyDisplay() {
    if (!userKeySnippet) return;
    if (state.apiKey) {
      const lastFour = state.apiKey.slice(-4);
      userKeySnippet.textContent = '...' + lastFour;
    } else {
      userKeySnippet.textContent = '...anon';
    }
  }

  function getAuthHeaders(extraHeaders = {}) {
    const headers = { ...extraHeaders };
    if (state.apiKey) {
      headers['Authorization'] = 'Bearer ' + state.apiKey;
    }
    return headers;
  }

  async function apiFetch(url, options = {}) {
    const finalOptions = {
      ...options,
      headers: getAuthHeaders(options.headers || {})
    };

    try {
      const response = await fetch(url, finalOptions);

      if (response.status === 401) {
        showToast('Authentication required (401). Please check your API key.', 'toast-error');
        openApiKeyModal();
        return { ok: false, status: 401, data: null };
      }

      if (response.status === 403) {
        showToast('Access denied (403). Admin permissions required for this action.', 'toast-attention');
        return { ok: false, status: 403, data: null };
      }

      if (response.status === 404) {
        return { ok: false, status: 404, data: null };
      }

      if (response.status === 429) {
        const retryAfter = response.headers.get('Retry-After') || 'a moment';
        showToast(`Rate limit reached (429). Please retry after ${retryAfter} seconds.`, 'toast-attention');
        return { ok: false, status: 429, data: null };
      }

      if (!response.ok) {
        let errDetail = response.statusText;
        try {
          const errJson = await response.json();
          if (errJson && errJson.detail) errDetail = errJson.detail;
        } catch (_) {}
        return { ok: false, status: response.status, detail: errDetail, data: null };
      }

      const contentType = response.headers.get('content-type') || '';
      let data = null;
      if (contentType.includes('application/json')) {
        data = await response.json();
      } else {
        data = await response.text();
      }
      return { ok: true, status: response.status, data };
    } catch (err) {
      console.error('API Fetch Network Error:', err);
      showToast('Network error connecting to API server.', 'toast-error');
      setOnlineStatus(false);
      return { ok: false, status: 0, detail: err.message, data: null };
    }
  }

  function setOnlineStatus(isOnline) {
    if (!statusDot || !statusText) return;
    if (isOnline) {
      statusDot.className = 'status-dot';
      statusText.textContent = 'Online';
    } else {
      statusDot.className = 'status-dot offline';
      statusText.textContent = 'Offline';
    }
  }

  // --- Screen Switching Navigation ---
  function showScreen(screenId) {
    state.currentScreen = screenId;
    document.querySelectorAll('.screen-view').forEach(view => {
      view.classList.remove('active');
    });

    const targetScreen = document.getElementById('screen-' + screenId);
    if (targetScreen) {
      targetScreen.classList.add('active');
    }

    navTabs.forEach(tab => {
      if (tab.getAttribute('data-screen') === screenId) {
        tab.classList.add('active');
      } else {
        tab.classList.remove('active');
      }
    });

    // Trigger screen-specific refresh
    if (screenId === 'home') {
      loadDashboardData();
    } else if (screenId === 'approvals' && typeof window.AtlasApprovals?.refresh === 'function') {
      window.AtlasApprovals.refresh();
    } else if (screenId === 'library' && typeof window.AtlasLibrary?.refresh === 'function') {
      window.AtlasLibrary.refresh();
    }
  }

  // --- Theme Toggle ---
  function applyTheme(theme) {
    state.theme = theme;
    if (theme === 'dark') {
      document.documentElement.setAttribute('data-theme', 'dark');
      localStorage.setItem('atlas_theme', 'dark');
    } else {
      document.documentElement.removeAttribute('data-theme');
      localStorage.setItem('atlas_theme', 'light');
    }
  }

  function toggleTheme() {
    const nextTheme = state.theme === 'dark' ? 'light' : 'dark';
    applyTheme(nextTheme);
  }

  // --- Modal Management ---
  function openApiKeyModal() {
    if (apiKeyPromptModal) {
      promptApiKeyInput.value = state.apiKey;
      modalApiKeyError.classList.add('hidden');
      apiKeyPromptModal.classList.remove('hidden');
      promptApiKeyInput.focus();
    }
  }

  function closeApiKeyModal() {
    if (apiKeyPromptModal) {
      apiKeyPromptModal.classList.add('hidden');
    }
  }

  function checkInitialAuth() {
    if (!state.apiKey && apiKeyPromptModal) {
      // In dev mode with no key, prompt is available on avatar click
      // but we do not aggressively block user unless unauthorized
    }
  }

  // --- Notification Toasts ---
  function showToast(message, type = 'toast-info') {
    if (!toastContainer) return;
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.textContent = message;

    toastContainer.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateY(8px)';
      setTimeout(() => toast.remove(), 250);
    }, 4000);
  }

  // --- Text Escaping ---
  function escapeHtml(text) {
    if (text === null || text === undefined) return '';
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  // --- Event Bindings: Shell ---
  function bindShellEvents() {
    if (brandLink) {
      brandLink.addEventListener('click', (e) => {
        e.preventDefault();
        showScreen('home');
      });
    }

    navTabs.forEach(tab => {
      tab.addEventListener('click', () => {
        const screen = tab.getAttribute('data-screen');
        if (screen) showScreen(screen);
      });
    });

    if (btnThemeToggle) {
      btnThemeToggle.addEventListener('click', toggleTheme);
    }

    if (btnUserAvatar) {
      btnUserAvatar.addEventListener('click', openApiKeyModal);
    }

    if (btnCloseApiKeyPrompt) {
      btnCloseApiKeyPrompt.addEventListener('click', closeApiKeyModal);
    }

    if (btnCancelApiKey) {
      btnCancelApiKey.addEventListener('click', closeApiKeyModal);
    }

    if (btnToggleKeyVisibility && promptApiKeyInput) {
      btnToggleKeyVisibility.addEventListener('click', () => {
        if (promptApiKeyInput.type === 'password') {
          promptApiKeyInput.type = 'text';
          btnToggleKeyVisibility.textContent = 'Hide';
        } else {
          promptApiKeyInput.type = 'password';
          btnToggleKeyVisibility.textContent = 'Show';
        }
      });
    }

    if (btnSavePromptKey && promptApiKeyInput) {
      btnSavePromptKey.addEventListener('click', () => {
        const enteredKey = promptApiKeyInput.value.trim();
        setApiKey(enteredKey);
        closeApiKeyModal();
        showToast('API key updated successfully.', 'toast-success');
        loadDashboardData();
      });
    }

    if (globalSearchInput) {
      globalSearchInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          const query = globalSearchInput.value.trim();
          if (query) {
            globalSearchInput.value = '';
            startTaskFromPrompt(query);
          }
        }
      });
    }
  }

  // --- Event Bindings: Home Screen ---
  function bindHomeEvents() {
    if (btnHomeStart && homePromptInput) {
      btnHomeStart.addEventListener('click', () => {
        const prompt = homePromptInput.value.trim();
        if (prompt) {
          startTaskFromPrompt(prompt);
          homePromptInput.value = '';
        } else {
          homePromptInput.focus();
        }
      });
    }

    homeChips.forEach(chip => {
      chip.addEventListener('click', () => {
        const text = chip.getAttribute('data-prompt');
        if (text) {
          startTaskFromPrompt(text);
        }
      });
    });

    if (btnHomeViewAllApprovals) {
      btnHomeViewAllApprovals.addEventListener('click', () => showScreen('approvals'));
    }

    if (btnHomeReviewAction) {
      btnHomeReviewAction.addEventListener('click', () => showScreen('approvals'));
    }

    if (btnHomeViewLibrary) {
      btnHomeViewLibrary.addEventListener('click', () => showScreen('library'));
    }
  }

  // --- Task Launcher -> Transition to Assistant Screen ---
  function startTaskFromPrompt(promptText) {
    showScreen('assistant');
    if (typeof window.AtlasAssistant?.submitPrompt === 'function') {
      window.AtlasAssistant.submitPrompt(promptText);
    } else {
      // Fallback if Assistant module is loading
      const taskQ = document.getElementById('assistant-task-question');
      if (taskQ) taskQ.textContent = promptText;
    }
  }

  // --- Load Dashboard Data (Home Screen Bento) ---
  async function loadDashboardData() {
    setOnlineStatus(true);

    // 1. Fetch Health Check (/health)
    const healthRes = await apiFetch('/health');
    if (healthRes.ok && healthRes.data) {
      state.model = healthRes.data.model || 'Gemini';
      if (homeUsageModel) homeUsageModel.textContent = state.model;
    }

    // 2. Fetch Available Tools (/tools)
    const toolsRes = await apiFetch('/tools');
    if (toolsRes.ok && toolsRes.data) {
      state.toolsCount = toolsRes.data.total_tools || (toolsRes.data.tools ? toolsRes.data.tools.length : 0);
      state.tools = toolsRes.data.tools || [];
      if (homeUsageTools) homeUsageTools.textContent = String(state.toolsCount);
    }

    // 3. Fetch Knowledge Base Stats (/knowledge-base/stats)
    const kbRes = await apiFetch('/knowledge-base/stats');
    if (kbRes.ok && kbRes.data) {
      state.kbStats = kbRes.data;
      const docs = kbRes.data.documents_count || 0;
      const chunks = kbRes.data.chunks_count || 0;

      if (homeKbDocCount) homeKbDocCount.textContent = String(docs);
      if (homeKbChunkCount) homeKbChunkCount.textContent = String(chunks);

      // SVG Ring animation calculation
      if (homeKbRing) {
        const circumference = 251.2;
        const progress = Math.min(docs * 20, circumference);
        homeKbRing.style.strokeDashoffset = String(circumference - progress);
      }
      if (homeKbStatus) homeKbStatus.textContent = 'Synced';
    }

    // 4. Fetch Workflows (/workflows/tasks)
    const wfRes = await apiFetch('/workflows/tasks');
    if (wfRes.ok && wfRes.data) {
      state.workflows = wfRes.data;
      updateHomeApprovalsTile(wfRes.data);
    }

    // 5. Fetch Sessions (/sessions)
    const sessionsRes = await apiFetch('/sessions');
    if (sessionsRes.ok && sessionsRes.data) {
      state.sessions = sessionsRes.data.session_ids || [];
      updateHomeActivityTile(state.sessions);
    }
  }

  // --- Update Home Approvals Tile ---
  function updateHomeApprovalsTile(tasksMap) {
    const tasks = Object.entries(tasksMap || {});
    const pendingTasks = tasks.filter(([_, t]) => (t.status || '').toLowerCase() === 'pending_approval' || (t.status || '').toLowerCase() === 'pending');
    
    state.pendingApprovalsCount = pendingTasks.length;

    if (homeApprovalBadge) homeApprovalBadge.textContent = String(pendingTasks.length);
    if (navApprovalsBadge) navApprovalsBadge.textContent = String(pendingTasks.length);
    if (homeUsageWorkflows) homeUsageWorkflows.textContent = String(tasks.length);

    if (pendingTasks.length > 0) {
      const [firstTaskId, firstTask] = pendingTasks[0];
      if (homeApprovalEmpty) homeApprovalEmpty.classList.add('hidden');
      if (homeApprovalPreview) {
        homeApprovalPreview.classList.remove('hidden');
        if (homePreviewTaskId) homePreviewTaskId.textContent = '#' + firstTaskId;
        if (homePreviewDescription) homePreviewDescription.textContent = firstTask.goal || 'Approval required for proposed action.';
      }
    } else {
      if (homeApprovalEmpty) homeApprovalEmpty.classList.remove('hidden');
      if (homeApprovalPreview) homeApprovalPreview.classList.add('hidden');
    }
  }

  // --- Update Home Recent Activity Tile ---
  function updateHomeActivityTile(sessionsList) {
    if (homeActivityCount) {
      homeActivityCount.textContent = `${sessionsList.length} session${sessionsList.length === 1 ? '' : 's'}`;
    }

    if (!homeActivityList) return;
    homeActivityList.innerHTML = '';

    if (!sessionsList || sessionsList.length === 0) {
      const emptyDiv = document.createElement('div');
      emptyDiv.className = 'empty-state-inline';
      emptyDiv.textContent = 'No recent sessions found. Start a task above.';
      homeActivityList.appendChild(emptyDiv);
      return;
    }

    // Show last 5 sessions
    const recent = sessionsList.slice(0, 5);
    recent.forEach(sessId => {
      const item = document.createElement('div');
      item.className = 'activity-item';

      const info = document.createElement('div');
      info.className = 'activity-info';

      const title = document.createElement('span');
      title.className = 'activity-title';
      title.textContent = sessId;

      const time = document.createElement('span');
      time.className = 'activity-time';
      time.textContent = 'Active Workspace';

      info.appendChild(title);
      info.appendChild(time);

      const btnResume = document.createElement('button');
      btnResume.type = 'button';
      btnResume.className = 'btn-activity-resume';
      btnResume.textContent = 'Resume';
      btnResume.addEventListener('click', () => {
        state.sessionId = sessId;
        showScreen('assistant');
        if (typeof window.AtlasAssistant?.loadSession === 'function') {
          window.AtlasAssistant.loadSession(sessId);
        }
      });

      item.appendChild(info);
      item.appendChild(btnResume);
      homeActivityList.appendChild(item);
    });
  }

  // Export Atlas UI interface for sub-modules
  window.AtlasUI = {
    state,
    apiFetch,
    showScreen,
    showToast,
    escapeHtml,
    loadDashboardData,
    getApiKey,
    setApiKey
  };
});
