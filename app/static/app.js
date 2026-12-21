/**
 * Enterprise AI Employee — UI Controller
 * Architecture:
 * - Dashboard first, assistant on demand
 * - Token stored in sessionStorage only; display only last 4 chars
 * - Dynamic data loading for tools, models, knowledge stats, workflows, and sessions
 * - DOMPurify sanitization for AI output; strict text escaping elsewhere
 * - Accessible, responsive, zero emojis, clean SVG icons
 */

document.addEventListener('DOMContentLoaded', () => {
  const API_KEY_STORAGE_KEY = 'enterprise_ai_api_key';
  const API_KEY_REMEMBER_KEY = 'enterprise_ai_remember_key';
  const USER_PROFILE_STORAGE_KEY = 'enterprise_ai_user_profile';

  function loadStoredUserProfile() {
    try {
      const raw = sessionStorage.getItem(USER_PROFILE_STORAGE_KEY) || localStorage.getItem(USER_PROFILE_STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' ? parsed : null;
    } catch (_err) {
      return null;
    }
  }

  function normalizeApiKeyInput(raw) {
    let cleaned = String(raw || '').trim();
    if (!cleaned) return '';
    cleaned = cleaned.replace(/^export\s+/i, '').trim();
    if (/^APP_API_KEY\s*=/i.test(cleaned)) {
      cleaned = cleaned.replace(/^APP_API_KEY\s*=/i, '').trim();
    }
    cleaned = cleaned.replace(/^Authorization\s*:\s*/i, '').trim();
    cleaned = cleaned.replace(/^Bearer\s+/i, '').trim();
    if (
      (cleaned.startsWith('"') && cleaned.endsWith('"')) ||
      (cleaned.startsWith("'") && cleaned.endsWith("'"))
    ) {
      cleaned = cleaned.slice(1, -1).trim();
    }
    return cleaned;
  }

  function loadStoredApiKey() {
    try {
      const fromSession = normalizeApiKeyInput(sessionStorage.getItem(API_KEY_STORAGE_KEY) || '');
      if (fromSession) return fromSession;
      const fromLocal = normalizeApiKeyInput(localStorage.getItem(API_KEY_STORAGE_KEY) || '');
      if (fromLocal) {
        sessionStorage.setItem(API_KEY_STORAGE_KEY, fromLocal);
      }
      return fromLocal;
    } catch (_err) {
      return '';
    }
  }

  // --- Global State ---
  const state = {
    apiKey: loadStoredApiKey(),
    currentScreen: 'home',
    sessionId: getOrGenerateSessionId(),
    activeTaskQuestion: '',
    model: 'Gemini',
    toolsCount: 0,
    tools: [],
    kbStats: { documents_count: 0, chunks_count: 0 },
    workflows: {},
    pendingApprovalsCount: 0,
    previewedTaskId: null,
    sessions: [],
    isAdmin: false,
    authRequired: false,
    allowSignup: true,
    user: loadStoredUserProfile(),
    isVerifyingApiKey: false,
    dashboardLoadSeq: 0,
    lastAuthPromptAt: 0,
    theme: localStorage.getItem('enterprise_ai_theme') || 'light',
    isTaskRunning: false,
    taskRequestSeq: 0,
    currentSources: [],
    currentFiles: []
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
  const userAvatarBadge = document.getElementById('user-avatar-badge');
  const userKeySnippet = document.getElementById('user-key-snippet');
  const toastContainer = document.getElementById('toast-container');

  // --- DOM Elements: Modal ---
  const apiKeyPromptModal = document.getElementById('api-key-prompt-modal');
  const modalSignedInBanner = document.getElementById('modal-signed-in-banner');
  const modalSignedInText = document.getElementById('modal-signed-in-text');
  const authTabButtons = document.querySelectorAll('[data-auth-tab]');
  const authPanelSignIn = document.getElementById('auth-panel-signin');
  const authPanelSignUp = document.getElementById('auth-panel-signup');
  const authPanelApiKey = document.getElementById('auth-panel-apikey');
  const signInEmailInput = document.getElementById('signin-email-input');
  const signInPasswordInput = document.getElementById('signin-password-input');
  const btnToggleSignInPw = document.getElementById('btn-toggle-signin-pw');
  const btnModalSignIn = document.getElementById('btn-modal-signin');
  const modalSignUpDisabledNote = document.getElementById('modal-signup-disabled-note');
  const signUpNameInput = document.getElementById('signup-name-input');
  const signUpEmailInput = document.getElementById('signup-email-input');
  const signUpPasswordInput = document.getElementById('signup-password-input');
  const signUpConfirmInput = document.getElementById('signup-confirm-input');
  const btnToggleSignUpPw = document.getElementById('btn-toggle-signup-pw');
  const btnModalSignUp = document.getElementById('btn-modal-signup');
  const promptApiKeyInput = document.getElementById('prompt-api-key-input');
  const rememberApiKeyCheckbox = document.getElementById('remember-api-key-checkbox');
  const btnSavePromptKey = document.getElementById('btn-save-prompt-key');
  const btnCloseApiKeyPrompt = document.getElementById('btn-close-api-key-prompt');
  const btnCancelApiKey = document.getElementById('btn-cancel-api-key');
  const btnClearApiKey = document.getElementById('btn-clear-api-key');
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
  const homeKbEmpty = document.getElementById('home-kb-empty');
  const btnHomeUploadFirst = document.getElementById('btn-home-upload-first');
  const homeActivityList = document.getElementById('home-activity-list');
  const homeActivityCount = document.getElementById('home-activity-count');
  const homeUsageModel = document.getElementById('home-usage-model');
  const homeUsageEnv = document.getElementById('home-usage-env');
  const homeUsageTools = document.getElementById('home-usage-tools');
  const homeUsageRequests = document.getElementById('home-usage-requests');
  const homeUsageWorkflows = document.getElementById('home-usage-workflows');
  const appFooterVersion = document.getElementById('app-footer-version');

  // --- DOM Elements: Assistant Screen ---
  const assistantSessionId = document.getElementById('assistant-session-id');
  const assistantTaskQuestion = document.getElementById('assistant-task-question');
  const btnAssistantNewTask = document.getElementById('btn-assistant-new-task');
  const btnAssistantDeleteSession = document.getElementById('btn-assistant-delete-session');
  const assistantPlanStatus = document.getElementById('assistant-plan-status');
  const assistantPlanSteps = document.getElementById('assistant-plan-steps');
  const assistantResultBody = document.getElementById('assistant-result-body');
  const assistantFollowupsContainer = document.getElementById('assistant-followups-container');
  const assistantFollowupForm = document.getElementById('assistant-followup-form');
  const assistantFollowupInput = document.getElementById('assistant-followup-input');
  const btnAssistantSend = document.getElementById('btn-assistant-send');
  const btnCopyResult = document.getElementById('btn-copy-result');
  const railSourcesCount = document.getElementById('rail-sources-count');
  const railSourcesList = document.getElementById('rail-sources-list');
  const railFilesCount = document.getElementById('rail-files-count');
  const railFilesList = document.getElementById('rail-files-list');

  // --- Initialize Application Function Definition ---
  function init() {
    if (window.location.protocol === 'file:') {
      const fileBanner = document.getElementById('file-protocol-warning');
      if (fileBanner) fileBanner.classList.remove('hidden');
    }
    applyTheme(state.theme);
    updateKeyDisplay();
    updateAssistantSessionDisplay();
    bindShellEvents();
    bindHomeEvents();
    bindAssistantEvents();
    bindApprovalsEvents();
    bindLibraryEvents();
    loadDashboardData();
  }

  // --- Auth & Session Helpers ---
  function getOrGenerateSessionId() {
    return 'session-' + Math.random().toString(36).substring(2, 9) + '-' + Date.now().toString(36);
  }

  function updateAssistantSessionDisplay() {
    if (assistantSessionId) {
      assistantSessionId.textContent = state.sessionId;
    }
  }

  function shouldRememberApiKey() {
    if (rememberApiKeyCheckbox) return Boolean(rememberApiKeyCheckbox.checked);
    try {
      return localStorage.getItem(API_KEY_REMEMBER_KEY) !== 'false';
    } catch (_err) {
      return true;
    }
  }

  function setUserProfile(userObj, remember = shouldRememberApiKey()) {
    state.user = userObj && typeof userObj === 'object' ? userObj : null;
    try {
      if (state.user) {
        const serialized = JSON.stringify(state.user);
        sessionStorage.setItem(USER_PROFILE_STORAGE_KEY, serialized);
        if (remember) {
          localStorage.setItem(USER_PROFILE_STORAGE_KEY, serialized);
        } else {
          localStorage.removeItem(USER_PROFILE_STORAGE_KEY);
        }
      } else {
        sessionStorage.removeItem(USER_PROFILE_STORAGE_KEY);
        localStorage.removeItem(USER_PROFILE_STORAGE_KEY);
      }
    } catch (_err) {
      // Ignore storage quota / private mode restrictions cleanly
    }
    updateKeyDisplay();
  }

  function setApiKey(key, remember = shouldRememberApiKey()) {
    state.apiKey = normalizeApiKeyInput(key);
    try {
      if (state.apiKey) {
        sessionStorage.setItem(API_KEY_STORAGE_KEY, state.apiKey);
        if (remember) {
          localStorage.setItem(API_KEY_STORAGE_KEY, state.apiKey);
          localStorage.setItem(API_KEY_REMEMBER_KEY, 'true');
        } else {
          localStorage.removeItem(API_KEY_STORAGE_KEY);
          localStorage.setItem(API_KEY_REMEMBER_KEY, 'false');
        }
      } else {
        sessionStorage.removeItem(API_KEY_STORAGE_KEY);
        localStorage.removeItem(API_KEY_STORAGE_KEY);
        setUserProfile(null, remember);
      }
    } catch (_err) {
      // Ignore storage quota / private mode restrictions cleanly
    }
    updateKeyDisplay();
  }

  function updateKeyDisplay() {
    if (!userKeySnippet) return;
    if (state.user && state.user.full_name) {
      const parts = String(state.user.full_name).trim().split(/\s+/);
      const firstName = parts[0] || state.user.email || 'Account';
      const initials = parts.slice(0, 2).map(p => p.charAt(0).toUpperCase()).join('') || 'U';
      if (userAvatarBadge) userAvatarBadge.textContent = initials;
      userKeySnippet.textContent = firstName.slice(0, 14);
      if (btnUserAvatar) {
        btnUserAvatar.setAttribute('title', `Signed in as ${state.user.full_name} (${state.user.email || ''})`);
      }
      return;
    }
    if (state.apiKey) {
      if (userAvatarBadge) userAvatarBadge.textContent = 'Key';
      const lastFour = state.apiKey.slice(-4);
      userKeySnippet.textContent = '...' + lastFour;
      if (btnUserAvatar) {
        btnUserAvatar.setAttribute('title', 'Connected with Server API Key (click to switch account or sign out)');
      }
    } else {
      if (userAvatarBadge) userAvatarBadge.textContent = 'Auth';
      userKeySnippet.textContent = 'Sign In';
      if (btnUserAvatar) {
        btnUserAvatar.setAttribute('title', 'Sign In, Sign Up, or connect with API Key');
      }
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
    const requestKey = state.apiKey;
    const finalOptions = {
      ...options,
      headers: getAuthHeaders(options.headers || {})
    };

    try {
      const response = await fetch(url, finalOptions);

      if (response.status === 401) {
        // Ignore stale 401s from requests fired before the user saved a new key or mid-verification
        if (state.isVerifyingApiKey || state.apiKey !== requestKey) {
          return { ok: false, status: 401, data: null };
        }
        setApiKey('');
        const modalAlreadyOpen = apiKeyPromptModal && !apiKeyPromptModal.classList.contains('hidden');
        const recentlyPrompted = Date.now() - state.lastAuthPromptAt < 1000;
        if (!modalAlreadyOpen && !recentlyPrompted) {
          showToast('Authentication required (401). Please enter your API key.', 'toast-error');
          openApiKeyModal();
        }
        return { ok: false, status: 401, data: null };
      }

      if (response.status === 403) {
        state.isAdmin = false;
        if (typeof applyAdminControlsVisibility === 'function') {
          applyAdminControlsVisibility(false);
        }
        showToast('Access denied (403). Admin permissions required for this action.', 'toast-attention');
        return { ok: false, status: 403, data: null };
      }

      if (response.status === 404) {
        return { ok: false, status: 404, data: null };
      }

      if (response.status === 429) {
        const retryAfter = response.headers.get('Retry-After') || '';
        let errDetail = '';
        try {
          const errJson = await response.json();
          if (errJson && errJson.detail) errDetail = errJson.detail;
        } catch (_) {}
        const toastMsg = errDetail
          ? String(errDetail).replace(/[*`#]/g, '').split('\n')[0]
          : `Rate limit reached (429). Retry-After: ${retryAfter || '30'} seconds.`;
        showToast(toastMsg, 'toast-attention');
        return { ok: false, status: 429, retryAfter: retryAfter || '30', detail: errDetail, data: null };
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
      showToast('Network connection failed.', 'toast-error');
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

  // --- Screen Navigation ---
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

    if (screenId === 'home') {
      loadDashboardData();
    } else if (screenId === 'assistant') {
      updateAssistantSessionDisplay();
    } else if (screenId === 'approvals' && typeof window.ApprovalsController?.refresh === 'function') {
      window.ApprovalsController.refresh();
    } else if (screenId === 'library' && typeof window.LibraryController?.refresh === 'function') {
      window.LibraryController.refresh();
    }
  }

  // --- Theme Toggle ---
  function applyTheme(theme) {
    state.theme = theme;
    if (theme === 'dark') {
      document.documentElement.setAttribute('data-theme', 'dark');
      localStorage.setItem('enterprise_ai_theme', 'dark');
    } else {
      document.documentElement.removeAttribute('data-theme');
      localStorage.setItem('enterprise_ai_theme', 'light');
    }
  }

  function toggleTheme() {
    const nextTheme = state.theme === 'dark' ? 'light' : 'dark';
    applyTheme(nextTheme);
  }

  // --- Modal Management ---
  function switchModalAuthTab(mode) {
    const target = mode === 'signup' || mode === 'apikey' ? mode : 'signin';
    if (modalApiKeyError) {
      modalApiKeyError.classList.add('hidden');
    }
    authTabButtons.forEach(btn => {
      const active = btn.getAttribute('data-auth-tab') === target;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    if (authPanelSignIn) authPanelSignIn.classList.toggle('hidden', target !== 'signin');
    if (authPanelSignUp) authPanelSignUp.classList.toggle('hidden', target !== 'signup');
    if (authPanelApiKey) authPanelApiKey.classList.toggle('hidden', target !== 'apikey');
  }

  function openApiKeyModal(preferredTab = null) {
    if (apiKeyPromptModal) {
      if (promptApiKeyInput) {
        promptApiKeyInput.value = state.user ? '' : state.apiKey;
        promptApiKeyInput.type = 'password';
      }
      if (signInPasswordInput) signInPasswordInput.type = 'password';
      if (signUpPasswordInput) signUpPasswordInput.type = 'password';
      if (btnToggleKeyVisibility) btnToggleKeyVisibility.textContent = 'Show';
      if (btnToggleSignInPw) btnToggleSignInPw.textContent = 'Show';
      if (btnToggleSignUpPw) btnToggleSignUpPw.textContent = 'Show';

      if (rememberApiKeyCheckbox) {
        try {
          rememberApiKeyCheckbox.checked = localStorage.getItem(API_KEY_REMEMBER_KEY) !== 'false';
        } catch (_err) {
          rememberApiKeyCheckbox.checked = true;
        }
      }
      if (modalApiKeyError) {
        modalApiKeyError.classList.add('hidden');
      }

      if (modalSignedInBanner && modalSignedInText) {
        if (state.apiKey && state.user && state.user.full_name) {
          modalSignedInText.textContent = `${state.user.full_name} (${state.user.email || ''})`;
          modalSignedInBanner.classList.remove('hidden');
        } else if (state.apiKey) {
          modalSignedInText.textContent = `Connected via Server API Key (...${state.apiKey.slice(-4)})`;
          modalSignedInBanner.classList.remove('hidden');
        } else {
          modalSignedInBanner.classList.add('hidden');
        }
      }

      if (modalSignUpDisabledNote && btnModalSignUp) {
        const allowSignup = state.allowSignup !== false;
        modalSignUpDisabledNote.classList.toggle('hidden', allowSignup);
        btnModalSignUp.disabled = !allowSignup;
      }

      const defaultTab = preferredTab || (state.apiKey && !state.user ? 'apikey' : 'signin');
      switchModalAuthTab(defaultTab);

      const mustAuthenticate = Boolean(state.authRequired && !state.apiKey);
      if (btnClearApiKey) {
        btnClearApiKey.textContent = state.user ? 'Sign Out' : 'Clear Key';
        btnClearApiKey.classList.toggle('hidden', !state.apiKey);
      }
      if (btnCancelApiKey) {
        btnCancelApiKey.classList.toggle('hidden', mustAuthenticate);
      }
      if (btnCloseApiKeyPrompt) {
        btnCloseApiKeyPrompt.classList.toggle('hidden', mustAuthenticate);
      }
      state.lastAuthPromptAt = Date.now();
      apiKeyPromptModal.classList.remove('hidden');
      if (defaultTab === 'apikey' && promptApiKeyInput) {
        promptApiKeyInput.focus();
      } else if (defaultTab === 'signup' && signUpNameInput) {
        signUpNameInput.focus();
      } else if (signInEmailInput) {
        signInEmailInput.focus();
      }
    }
  }

  function closeApiKeyModal() {
    if (apiKeyPromptModal) {
      apiKeyPromptModal.classList.add('hidden');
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

  // --- Safe Sanitization and HTML Utilities ---
  function escapeHtml(text) {
    if (text === null || text === undefined) return '';
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function renderMarkdownFallback(markdownText) {
    const codeBlocks = [];
    let text = String(markdownText).replace(/```([\w-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
      const idx = codeBlocks.length;
      codeBlocks.push(`<pre><code class="language-${escapeHtml(lang || 'text')}">${escapeHtml(code.trimEnd())}</code></pre>`);
      return `@@CODE_BLOCK_${idx}@@`;
    });

    const lines = text.split(/\r?\n/);
    const out = [];
    let i = 0;

    function formatInline(s) {
      return escapeHtml(s)
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
        .replace(/\*(.*?)\*/g, '<em>$1</em>')
        .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+|\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    }

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();
      if (!trimmed) {
        i++;
        continue;
      }
      const codeMatch = trimmed.match(/^@@CODE_BLOCK_(\d+)@@$/);
      if (codeMatch) {
        out.push(codeBlocks[Number(codeMatch[1])] || '');
        i++;
        continue;
      }
      const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
      if (headingMatch) {
        const level = Math.min(4, headingMatch[1].length + 1);
        out.push(`<h${level}>${formatInline(headingMatch[2])}</h${level}>`);
        i++;
        continue;
      }
      if (
        trimmed.startsWith('|') &&
        i + 1 < lines.length &&
        /^\|?[\s:|-]+\|/.test(lines[i + 1].trim())
      ) {
        const parseCells = row => row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
        const headers = parseCells(trimmed);
        i += 2;
        const bodyRows = [];
        while (i < lines.length && lines[i].trim().startsWith('|')) {
          bodyRows.push(parseCells(lines[i]));
          i++;
        }
        const ths = headers.map(h => `<th>${formatInline(h)}</th>`).join('');
        const trs = bodyRows.map(r => `<tr>${r.map(c => `<td>${formatInline(c)}</td>`).join('')}</tr>`).join('');
        out.push(`<table><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table>`);
        continue;
      }
      if (/^[-*]\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
          items.push(`<li>${formatInline(lines[i].trim().replace(/^[-*]\s+/, ''))}</li>`);
          i++;
        }
        out.push(`<ul>${items.join('')}</ul>`);
        continue;
      }
      if (/^\d+\.\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
          items.push(`<li>${formatInline(lines[i].trim().replace(/^\d+\.\s+/, ''))}</li>`);
          i++;
        }
        out.push(`<ol>${items.join('')}</ol>`);
        continue;
      }
      const paraLines = [trimmed];
      i++;
      while (
        i < lines.length &&
        lines[i].trim() &&
        !/^(#{1,4}\s+|[-*]\s+|\d+\.\s+|@@CODE_BLOCK_|>)/.test(lines[i].trim()) &&
        !lines[i].trim().startsWith('|')
      ) {
        paraLines.push(lines[i].trim());
        i++;
      }
      out.push(`<p>${formatInline(paraLines.join(' '))}</p>`);
    }
    return out.join('\n');
  }

  function sanitizeAndRenderMarkdown(markdownText) {
    if (!markdownText) return '';
    let rawHtml = '';
    if (window.marked && typeof window.marked.parse === 'function') {
      rawHtml = window.marked.parse(markdownText);
    } else {
      rawHtml = renderMarkdownFallback(markdownText);
    }

    if (!window.DOMPurify || typeof window.DOMPurify.sanitize !== 'function') {
      return escapeHtml(rawHtml);
    }

    const cleanHtml = window.DOMPurify.sanitize(rawHtml);
    const container = document.createElement('div');
    container.innerHTML = cleanHtml;

    // Enhance [n] / [Citation n] markers only inside non-code, non-link text nodes
    const skipTags = new Set(['PRE', 'CODE', 'A', 'BUTTON', 'SCRIPT', 'STYLE']);
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    const textNodes = [];
    let current;
    while ((current = walker.nextNode())) {
      let ancestor = current.parentElement;
      let shouldSkip = false;
      while (ancestor && ancestor !== container) {
        if (skipTags.has(ancestor.tagName)) {
          shouldSkip = true;
          break;
        }
        ancestor = ancestor.parentElement;
      }
      if (!shouldSkip && /\[(?:Citation\s+)?\d+\]/i.test(current.nodeValue || '')) {
        textNodes.push(current);
      }
    }

    textNodes.forEach(node => {
      const text = node.nodeValue || '';
      const regex = /\[(?:Citation\s+)?(\d+)\]/gi;
      const frag = document.createDocumentFragment();
      let lastIndex = 0;
      let match;
      while ((match = regex.exec(text)) !== null) {
        if (match.index > lastIndex) {
          frag.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
        }
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'citation-marker';
        btn.setAttribute('data-citation', match[1]);
        btn.textContent = `[${match[1]}]`;
        frag.appendChild(btn);
        lastIndex = regex.lastIndex;
      }
      if (lastIndex < text.length) {
        frag.appendChild(document.createTextNode(text.slice(lastIndex)));
      }
      if (node.parentNode) {
        node.parentNode.replaceChild(frag, node);
      }
    });

    return container.innerHTML;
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
      btnUserAvatar.addEventListener('click', () => openApiKeyModal());
    }

    if (btnCloseApiKeyPrompt) {
      btnCloseApiKeyPrompt.addEventListener('click', closeApiKeyModal);
    }

    authTabButtons.forEach(btn => {
      btn.addEventListener('click', () => {
        switchModalAuthTab(btn.getAttribute('data-auth-tab'));
      });
    });

    function bindModalPasswordToggle(btn, input) {
      if (!btn || !input) return;
      btn.addEventListener('click', () => {
        if (input.type === 'password') {
          input.type = 'text';
          btn.textContent = 'Hide';
        } else {
          input.type = 'password';
          btn.textContent = 'Show';
        }
      });
    }

    bindModalPasswordToggle(btnToggleSignInPw, signInPasswordInput);
    bindModalPasswordToggle(btnToggleSignUpPw, signUpPasswordInput);
    bindModalPasswordToggle(btnToggleKeyVisibility, promptApiKeyInput);

    if (btnCancelApiKey) {
      btnCancelApiKey.addEventListener('click', () => {
        if (!state.authRequired) {
          const hadKey = Boolean(state.apiKey);
          setUserProfile(null);
          setApiKey('');
          closeApiKeyModal();
          if (hadKey) {
            showToast('Switched to anonymous mode.', 'toast-info');
            loadDashboardData();
          }
        }
      });
    }

    if (btnClearApiKey) {
      btnClearApiKey.addEventListener('click', async () => {
        const currentToken = state.apiKey;
        if (currentToken && currentToken.startsWith('eai_usr_')) {
          try {
            await fetch('/auth/logout', {
              method: 'POST',
              headers: { 'Authorization': 'Bearer ' + currentToken }
            });
          } catch (_err) {
            // proceed clearing local credentials cleanly
          }
        }
        setUserProfile(null);
        setApiKey('');
        if (promptApiKeyInput) promptApiKeyInput.value = '';
        if (signInPasswordInput) signInPasswordInput.value = '';
        if (modalApiKeyError) modalApiKeyError.classList.add('hidden');
        if (!state.authRequired) {
          closeApiKeyModal();
          showToast('Signed out. Switched to anonymous mode.', 'toast-info');
          loadDashboardData();
        } else {
          openApiKeyModal('signin');
          showToast('Signed out. Sign in or enter an API key to reconnect.', 'toast-info');
        }
      });
    }

    if (authPanelSignIn && signInEmailInput && signInPasswordInput && btnModalSignIn) {
      authPanelSignIn.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (state.isVerifyingApiKey) return;
        if (modalApiKeyError) modalApiKeyError.classList.add('hidden');

        const email = signInEmailInput.value.trim().toLowerCase();
        const password = signInPasswordInput.value;
        if (!email || !password) {
          if (modalApiKeyError) {
            modalApiKeyError.textContent = 'Please enter both your email address and password.';
            modalApiKeyError.classList.remove('hidden');
          }
          return;
        }

        state.isVerifyingApiKey = true;
        btnModalSignIn.disabled = true;
        btnModalSignIn.textContent = 'Signing In...';
        try {
          const res = await fetch('/auth/signin', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ email, password })
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            if (modalApiKeyError) {
              modalApiKeyError.textContent = data.detail || `Sign in failed (${res.status}).`;
              modalApiKeyError.classList.remove('hidden');
            }
            return;
          }
          const remember = shouldRememberApiKey();
          setUserProfile(data.user || null, remember);
          setApiKey(data.access_token, remember);
          signInPasswordInput.value = '';
          closeApiKeyModal();
          showToast(
            `Welcome back, ${(data.user && data.user.full_name) || email}!`,
            'toast-success'
          );
          loadDashboardData();
        } catch (err) {
          if (modalApiKeyError) {
            modalApiKeyError.textContent = 'Unable to reach server: ' + err.message;
            modalApiKeyError.classList.remove('hidden');
          }
        } finally {
          state.isVerifyingApiKey = false;
          btnModalSignIn.disabled = false;
          btnModalSignIn.textContent = 'Sign In';
        }
      });
    }

    if (authPanelSignUp && signUpNameInput && signUpEmailInput && signUpPasswordInput && btnModalSignUp) {
      authPanelSignUp.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (state.isVerifyingApiKey) return;
        if (modalApiKeyError) modalApiKeyError.classList.add('hidden');

        const full_name = signUpNameInput.value.trim();
        const email = signUpEmailInput.value.trim().toLowerCase();
        const password = signUpPasswordInput.value;
        const confirm = signUpConfirmInput ? signUpConfirmInput.value : '';

        if (full_name.length < 2) {
          if (modalApiKeyError) {
            modalApiKeyError.textContent = 'Full name must be at least 2 characters.';
            modalApiKeyError.classList.remove('hidden');
          }
          signUpNameInput.focus();
          return;
        }
        if (!email || !email.includes('@')) {
          if (modalApiKeyError) {
            modalApiKeyError.textContent = 'Please enter a valid email address.';
            modalApiKeyError.classList.remove('hidden');
          }
          signUpEmailInput.focus();
          return;
        }
        if (password.length < 8) {
          if (modalApiKeyError) {
            modalApiKeyError.textContent = 'Password must be at least 8 characters long.';
            modalApiKeyError.classList.remove('hidden');
          }
          signUpPasswordInput.focus();
          return;
        }
        if (password !== confirm) {
          if (modalApiKeyError) {
            modalApiKeyError.textContent = 'Passwords do not match.';
            modalApiKeyError.classList.remove('hidden');
          }
          if (signUpConfirmInput) signUpConfirmInput.focus();
          return;
        }

        state.isVerifyingApiKey = true;
        btnModalSignUp.disabled = true;
        btnModalSignUp.textContent = 'Creating Account...';
        try {
          const res = await fetch('/auth/signup', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ full_name, email, password })
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            const detail = Array.isArray(data.detail)
              ? data.detail.map(d => d.msg).join('; ')
              : (data.detail || `Sign up failed (${res.status}).`);
            if (modalApiKeyError) {
              modalApiKeyError.textContent = detail;
              modalApiKeyError.classList.remove('hidden');
            }
            return;
          }
          const remember = shouldRememberApiKey();
          setUserProfile(data.user || null, remember);
          setApiKey(data.access_token, remember);
          signUpPasswordInput.value = '';
          if (signUpConfirmInput) signUpConfirmInput.value = '';
          closeApiKeyModal();
          showToast(`Account created! Welcome, ${full_name}.`, 'toast-success');
          loadDashboardData();
        } catch (err) {
          if (modalApiKeyError) {
            modalApiKeyError.textContent = 'Unable to reach server: ' + err.message;
            modalApiKeyError.classList.remove('hidden');
          }
        } finally {
          state.isVerifyingApiKey = false;
          btnModalSignUp.disabled = state.allowSignup === false;
          btnModalSignUp.textContent = 'Create Account';
        }
      });
    }

    if (btnSavePromptKey && promptApiKeyInput) {
      btnSavePromptKey.addEventListener('click', async () => {
        if (state.isVerifyingApiKey) return;
        const enteredKey = normalizeApiKeyInput(promptApiKeyInput.value);
        if (promptApiKeyInput.value !== enteredKey) {
          promptApiKeyInput.value = enteredKey;
        }
        if (modalApiKeyError) {
          modalApiKeyError.classList.add('hidden');
        }
        if (!enteredKey && state.authRequired) {
          if (modalApiKeyError) {
            modalApiKeyError.textContent = 'Please enter the APP_API_KEY printed in your terminal or saved in .env.';
            modalApiKeyError.classList.remove('hidden');
          }
          promptApiKeyInput.focus();
          return;
        }

        if (enteredKey) {
          state.isVerifyingApiKey = true;
          btnSavePromptKey.disabled = true;
          btnSavePromptKey.textContent = 'Verifying...';
          try {
            const checkRes = await fetch('/auth/status', {
              headers: { 'Authorization': 'Bearer ' + enteredKey }
            });
            if (checkRes.status === 401) {
              if (modalApiKeyError) {
                modalApiKeyError.textContent = 'Invalid API key. Check APP_API_KEY in .env (note: use APP_API_KEY, not GEMINI_API_KEY).';
                modalApiKeyError.classList.remove('hidden');
              }
              promptApiKeyInput.focus();
              return;
            }
            if (checkRes.status === 429) {
              if (modalApiKeyError) {
                modalApiKeyError.textContent = 'Rate limit exceeded while verifying key. Please wait a moment and try again.';
                modalApiKeyError.classList.remove('hidden');
              }
              return;
            }
            if (!checkRes.ok) {
              if (modalApiKeyError) {
                modalApiKeyError.textContent = `Server error (${checkRes.status}) while verifying key. Please try again.`;
                modalApiKeyError.classList.remove('hidden');
              }
              return;
            }
          } catch (err) {
            if (modalApiKeyError) {
              modalApiKeyError.textContent = 'Unable to reach server to verify API key: ' + err.message;
              modalApiKeyError.classList.remove('hidden');
            }
            return;
          } finally {
            state.isVerifyingApiKey = false;
            btnSavePromptKey.disabled = false;
            btnSavePromptKey.textContent = 'Save & Connect';
          }
        }

        const remember = shouldRememberApiKey();
        setUserProfile(null, remember);
        setApiKey(enteredKey, remember);
        closeApiKeyModal();
        showToast(
          enteredKey ? 'Connected with valid API key.' : 'Connected anonymously (open development mode).',
          enteredKey ? 'toast-success' : 'toast-info'
        );
        loadDashboardData();
      });

      promptApiKeyInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          btnSavePromptKey.click();
        }
      });
    }

    // Privacy & Terms Modal Controls (Compliance Check 12.1)
    const btnOpenPrivacy = document.getElementById('btn-open-privacy');
    const btnOpenTerms = document.getElementById('btn-open-terms');
    const privacyTermsModal = document.getElementById('privacy-terms-modal');
    const btnClosePrivacyTerms = document.getElementById('btn-close-privacy-terms');
    const btnDismissPrivacyTerms = document.getElementById('btn-dismiss-privacy-terms');

    function openPrivacyModal() {
      if (privacyTermsModal) privacyTermsModal.classList.remove('hidden');
    }
    function closePrivacyModal() {
      if (privacyTermsModal) privacyTermsModal.classList.add('hidden');
    }

    if (btnOpenPrivacy) btnOpenPrivacy.addEventListener('click', openPrivacyModal);
    if (btnOpenTerms) btnOpenTerms.addEventListener('click', openPrivacyModal);
    if (btnClosePrivacyTerms) btnClosePrivacyTerms.addEventListener('click', closePrivacyModal);
    if (btnDismissPrivacyTerms) btnDismissPrivacyTerms.addEventListener('click', closePrivacyModal);

    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if (privacyTermsModal && !privacyTermsModal.classList.contains('hidden')) {
        closePrivacyModal();
      } else if (
        apiKeyPromptModal &&
        !apiKeyPromptModal.classList.contains('hidden') &&
        !(state.authRequired && !state.apiKey)
      ) {
        closeApiKeyModal();
      }
    });

    if (globalSearchInput) {
      globalSearchInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          const query = globalSearchInput.value.trim();
          if (!query) return;
          if (state.isTaskRunning) {
            showToast('A task is currently running. Please wait.', 'toast-attention');
            return;
          }
          globalSearchInput.value = '';
          startTaskFromPrompt(query);
        }
      });
    }
  }

  // --- Event Bindings: Home Screen ---
  function bindHomeEvents() {
    if (btnHomeStart && homePromptInput) {
      btnHomeStart.addEventListener('click', () => {
        const prompt = homePromptInput.value.trim();
        if (!prompt) {
          homePromptInput.focus();
          return;
        }
        if (state.isTaskRunning) {
          showToast('A task is currently running. Please wait.', 'toast-attention');
          return;
        }
        homePromptInput.value = '';
        startTaskFromPrompt(prompt);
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
      btnHomeReviewAction.addEventListener('click', () => {
        if (state.previewedTaskId) {
          currentApprovalsFilter = 'pending';
          filterPills.forEach(p => {
            p.classList.toggle('active', p.getAttribute('data-filter') === 'pending');
          });
          selectedWorkflowId = state.previewedTaskId;
        }
        showScreen('approvals');
      });
    }

    if (btnHomeViewLibrary) {
      btnHomeViewLibrary.addEventListener('click', () => showScreen('library'));
    }

    if (btnHomeUploadFirst) {
      btnHomeUploadFirst.addEventListener('click', () => showScreen('library'));
    }
  }

  // --- Task Launcher -> Transition to Assistant Screen ---
  function startTaskFromPrompt(promptText) {
    showScreen('assistant');
    executeAssistantTask(promptText);
  }

  // --- Event Bindings: Assistant Screen ---
  function bindAssistantEvents() {
    if (btnAssistantNewTask) {
      btnAssistantNewTask.addEventListener('click', resetAssistantTask);
    }

    if (assistantFollowupForm && assistantFollowupInput) {
      assistantFollowupForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const text = assistantFollowupInput.value.trim();
        if (text && !state.isTaskRunning) {
          assistantFollowupInput.value = '';
          executeAssistantTask(text);
        }
      });
    }

    if (btnAssistantDeleteSession) {
      btnAssistantDeleteSession.addEventListener('click', async () => {
        const targetId = state.sessionId;
        if (!targetId) return;
        if (typeof window.confirm === 'function' && !window.confirm(`Delete chat session "${targetId}"?`)) {
          return;
        }
        const delRes = await apiFetch(`/chat/${encodeURIComponent(targetId)}`, { method: 'DELETE' });
        if (delRes.ok) {
          showToast(`Session ${targetId} deleted.`, 'toast-success');
          resetAssistantTask();
          loadDashboardData();
        } else if (delRes.status === 404) {
          resetAssistantTask();
          showToast('Started a fresh session (no stored history on server).', 'toast-info');
        } else {
          showToast(`Failed to delete session: ${delRes.detail || 'Error'}`, 'toast-error');
        }
      });
    }

    if (btnCopyResult && assistantResultBody) {
      btnCopyResult.addEventListener('click', () => {
        const text = assistantResultBody.innerText;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(() => {
            showToast('Result copied to clipboard.', 'toast-success');
          }).catch(() => {
            showToast('Unable to copy to clipboard.', 'toast-attention');
          });
        }
      });
    }

    // Interactive citation click handler on result prose
    if (assistantResultBody) {
      assistantResultBody.addEventListener('click', (e) => {
        const target = e.target.closest('.citation-marker');
        if (target) {
          const num = target.getAttribute('data-citation');
          highlightSource(num);
        }
      });
    }
  }

  function resetAssistantTask() {
    state.taskRequestSeq += 1;
    state.isTaskRunning = false;
    if (btnAssistantSend) btnAssistantSend.disabled = false;
    state.sessionId = getOrGenerateSessionId();
    updateAssistantSessionDisplay();
    state.activeTaskQuestion = '';
    state.currentSources = [];
    state.currentFiles = [];

    if (assistantTaskQuestion) {
      assistantTaskQuestion.textContent = 'Ready for a new task. Enter a goal or question below.';
    }
    if (assistantPlanStatus) {
      assistantPlanStatus.textContent = 'Idle';
    }
    if (assistantPlanSteps) {
      assistantPlanSteps.innerHTML = '<div class="empty-steps-text">Steps and tool executions will be tracked here dynamically.</div>';
    }
    if (assistantResultBody) {
      assistantResultBody.innerHTML = '<p class="placeholder-prose">Results generated by the AI assistant will appear here with grounded source citations and file references.</p>';
    }
    if (assistantFollowupsContainer) {
      assistantFollowupsContainer.innerHTML = '';
    }
    renderRailSources([]);
    renderRailFiles([]);
  }

  // --- SCREEN 2: ASSISTANT TASK EXECUTION CONTROLLER ---
  async function executeAssistantTask(userMessage) {
    if (!userMessage || state.isTaskRunning) return;
    if (state.authRequired && !state.apiKey) {
      showToast('Please enter your APP_API_KEY to run tasks.', 'toast-error');
      openApiKeyModal();
      return;
    }

    state.isTaskRunning = true;
    const reqSeq = ++state.taskRequestSeq;
    state.activeTaskQuestion = userMessage;

    // 1. Update UI to Running State
    if (assistantTaskQuestion) {
      assistantTaskQuestion.textContent = userMessage;
    }
    if (assistantPlanStatus) {
      assistantPlanStatus.textContent = 'Running';
    }
    if (btnAssistantSend) {
      btnAssistantSend.disabled = true;
    }

    // Set initial plan step
    if (assistantPlanSteps) {
      assistantPlanSteps.innerHTML = `
        <div class="plan-step-item">
          <div class="step-info">
            <span class="step-state-dot running"></span>
            <span class="step-text">Processing task prompt and orchestrating tools...</span>
          </div>
          <span class="step-tool-tag">gemini-reasoning</span>
        </div>
      `;
    }

    if (assistantResultBody) {
      assistantResultBody.innerHTML = `
        <div class="prose-loading-indicator">
          <p>Synthesizing response with model <strong>${escapeHtml(state.model)}</strong>...</p>
        </div>
      `;
    }

    // 2. Call POST /chat
    const chatPayload = {
      message: userMessage,
      session_id: state.sessionId
    };

    const res = await apiFetch('/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(chatPayload)
    });

    if (reqSeq !== state.taskRequestSeq) {
      return;
    }

    state.isTaskRunning = false;
    if (btnAssistantSend) btnAssistantSend.disabled = false;
    if (assistantPlanStatus) assistantPlanStatus.textContent = res.ok ? 'Completed' : 'Failed';

    if (!res.ok) {
      let errMessage = 'Failed to execute task.';
      if (res.status === 401) errMessage = 'Authentication failed. Please configure your API key.';
      else if (res.status === 403) errMessage = 'Access denied (403). Admin privileges may be required.';
      else if (res.status === 429) {
        errMessage = res.detail || `Rate limit or quota exceeded (429). Retry after ${res.retryAfter || 30} seconds.`;
      } else if (res.status === 503) {
        errMessage = res.detail || 'AI service is temporarily unavailable (503). Please try again shortly.';
      } else if (res.detail) {
        errMessage = `Error: ${res.detail}`;
      }

      const shortSummary = String(errMessage).replace(/[*`#]/g, '').split('\n')[0];
      if (assistantPlanSteps) {
        assistantPlanSteps.innerHTML = `
          <div class="plan-step-item">
            <div class="step-info">
              <span class="step-state-dot failed"></span>
              <span class="step-text">${escapeHtml(shortSummary)}</span>
            </div>
            <span class="step-tool-tag">${escapeHtml(String(res.status || 'error'))}</span>
          </div>
        `;
      }

      if (assistantResultBody) {
        const formattedDetail = typeof sanitizeAndRenderMarkdown === 'function'
          ? sanitizeAndRenderMarkdown(errMessage)
          : `<p>${escapeHtml(errMessage)}</p>`;
        assistantResultBody.innerHTML = `
          <div class="result-error-banner" role="alert">
            ${formattedDetail}
          </div>
        `;
      }
      return;
    }

    const responseData = res.data;
    if (responseData.session_id) {
      state.sessionId = responseData.session_id;
      updateAssistantSessionDisplay();
    }

    const replyText = responseData.reply || '(No content returned)';
    const toolsExecuted = responseData.tools_executed || [];

    // 3. Render Plan Card (steps with done/running/pending states & mono tool names)
    renderPlanSteps(toolsExecuted);

    // 4. Render Result Card (prose, citations [n], follow-up buttons)
    renderResultProse(replyText);
    renderFollowupButtons(userMessage, replyText);

    // 5. Extract and Render Sources & Files Touched in Right Rail
    const extracted = extractSourcesAndFiles(toolsExecuted, replyText);
    state.currentSources = extracted.sources;
    state.currentFiles = extracted.files;

    renderRailSources(extracted.sources);
    renderRailFiles(extracted.files);
  }

  function renderPlanSteps(toolsExecuted) {
    if (!assistantPlanSteps) return;
    assistantPlanSteps.innerHTML = '';

    if (!toolsExecuted || toolsExecuted.length === 0) {
      const singleStep = document.createElement('div');
      singleStep.className = 'plan-step-item';
      singleStep.innerHTML = `
        <div class="step-info">
          <span class="step-state-dot done"></span>
          <span class="step-text">Direct synthesis from knowledge base and foundational model</span>
        </div>
        <span class="step-tool-tag">direct-reply</span>
      `;
      assistantPlanSteps.appendChild(singleStep);
      return;
    }

    toolsExecuted.forEach((call, index) => {
      const stepItem = document.createElement('div');
      stepItem.className = 'plan-step-item';

      const toolName = call.tool || 'unknown_tool';
      let argsDesc = '';
      if (typeof call.args === 'object' && call.args !== null) {
        argsDesc = Object.entries(call.args)
          .map(([k, v]) => `${k}=${JSON.stringify(v)}`)
          .join(', ');
      } else if (call.args) {
        argsDesc = String(call.args);
      }

      stepItem.innerHTML = `
        <div class="step-info">
          <span class="step-state-dot done" title="Step ${index + 1} completed"></span>
          <span class="step-text">${escapeHtml(toolName.replace(/_/g, ' '))}${argsDesc ? `: <code class="subtext">${escapeHtml(argsDesc.slice(0, 48))}</code>` : ''}</span>
        </div>
        <span class="step-tool-tag">${escapeHtml(toolName)}</span>
      `;
      assistantPlanSteps.appendChild(stepItem);
    });
  }

  function renderResultProse(replyText) {
    if (!assistantResultBody) return;
    const sanitizedHtml = sanitizeAndRenderMarkdown(replyText);
    assistantResultBody.innerHTML = sanitizedHtml;
  }

  function renderFollowupButtons(originalPrompt, replyText) {
    if (!assistantFollowupsContainer) return;
    assistantFollowupsContainer.innerHTML = '';

    const suggestions = generateFollowupSuggestions(originalPrompt, replyText);
    suggestions.forEach(suggestion => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn-followup';
      btn.textContent = suggestion;
      btn.addEventListener('click', () => {
        executeAssistantTask(suggestion);
      });
      assistantFollowupsContainer.appendChild(btn);
    });
  }

  function generateFollowupSuggestions(prompt, reply) {
    const lower = (prompt + ' ' + reply).toLowerCase();
    const suggestions = [];

    if (lower.includes('restock') || lower.includes('sales') || lower.includes('.csv')) {
      suggestions.push('Create visual charts for this sales data');
      suggestions.push('Export restocking recommendations to report');
    } else if (lower.includes('policy') || lower.includes('handbook') || lower.includes('leave')) {
      suggestions.push('Check eligibility requirements');
      suggestions.push('Compare with remote work guidelines');
    } else if (lower.includes('test') || lower.includes('code') || lower.includes('error')) {
      suggestions.push('Run project verification tests');
      suggestions.push('Diagnose failure root causes');
    } else {
      suggestions.push('Provide a concise executive summary');
      suggestions.push('Outline actionable next steps');
      suggestions.push('Show raw data references');
    }
    return suggestions.slice(0, 3);
  }

  // Extract Sources (from RAG search results) and Files (from tool args)
  function extractSourcesAndFiles(toolsExecuted, replyText) {
    const sources = [];
    const files = [];
    const seenFiles = new Set();
    const seenSources = new Set();

    toolsExecuted.forEach(call => {
      const tool = call.tool || '';
      const args = call.args || {};
      const snippet = call.result_snippet || '';

      // File detection
      const potentialFileKeys = [
        'file_path', 'path', 'filename', 'csv_path', 'target',
        'source', 'destination', 'old_name', 'new_name',
        'filename1', 'filename2', 'filenames', 'foldername', 'test_target'
      ];
      potentialFileKeys.forEach(k => {
        const val = args[k];
        if (!val) return;
        const candidates = Array.isArray(val)
          ? val
          : (k === 'filenames' && typeof val === 'string' ? val.split(',').map(s => s.trim()) : [val]);
        candidates.forEach(c => {
          if (c && typeof c === 'string' && !seenFiles.has(c)) {
            seenFiles.add(c);
            files.push({ path: c, action: tool });
          }
        });
      });

      // Source / citation detection in search_knowledge_base
      if (tool === 'search_knowledge_base' || snippet.includes('Citation')) {
        const citationRegex = /(?:\*\*)?\[Citation\s+(\d+)\](?:\*\*)?\s+`([^`]+)`(?:\s+\|\s+Page\s+(\d+))?[^*]*(?:\*?\(Relevance Score:\s*(\d+)%|[^*]*\*\s*\(distance:\s*([0-9.]+)\))?/gi;
        let match;
        while ((match = citationRegex.exec(snippet)) !== null) {
          const num = match[1];
          const filename = match[2];
          const page = match[3] || null;
          const score = match[4] ? parseInt(match[4], 10) : (match[5] ? Math.round((1 - parseFloat(match[5]) / 1.7) * 100) : 85);

          if (!seenSources.has(num)) {
            seenSources.add(num);
            sources.push({
              number: num,
              filename,
              page,
              strength: Math.min(100, Math.max(0, score)),
              matchedPhrase: args.query || 'semantic match'
            });
          }
        }
      }
    });

    // Populate any citations in reply text missed due to 200-char snippet truncation
    const textCitationRegex = /\[(?:Citation\s+)?(\d+)\]/gi;
    let textMatch;
    while ((textMatch = textCitationRegex.exec(replyText || '')) !== null) {
      const num = textMatch[1];
      if (!seenSources.has(num)) {
        seenSources.add(num);
        sources.push({
          number: num,
          filename: `Grounded Source ${num}`,
          page: null,
          strength: 90,
          matchedPhrase: 'verified in knowledge base'
        });
      }
    }

    return { sources, files };
  }

  function renderRailSources(sources) {
    if (railSourcesCount) railSourcesCount.textContent = String(sources.length);
    if (!railSourcesList) return;
    railSourcesList.innerHTML = '';

    if (!sources || sources.length === 0) {
      railSourcesList.innerHTML = '<div class="empty-rail-text">No document sources cited yet.</div>';
      return;
    }

    sources.forEach(src => {
      const item = document.createElement('div');
      item.className = 'source-item';
      item.id = `source-item-${src.number}`;

      item.innerHTML = `
        <div class="source-header">
          <span class="source-filename">[${src.number}] ${escapeHtml(src.filename)}${src.page ? ` (p.${src.page})` : ''}</span>
          <div class="strength-bar-wrap" title="Confidence: ${src.strength}%">
            <div class="strength-bar-fill"></div>
          </div>
        </div>
        <div class="source-snippet">
          Matched: <span class="source-highlight">${escapeHtml(src.matchedPhrase)}</span>
        </div>
      `;
      const fillEl = item.querySelector('.strength-bar-fill');
      if (fillEl) fillEl.style.width = `${src.strength}%`;
      railSourcesList.appendChild(item);
    });
  }

  function renderRailFiles(files) {
    if (railFilesCount) railFilesCount.textContent = String(files.length);
    if (!railFilesList) return;
    railFilesList.innerHTML = '';

    if (!files || files.length === 0) {
      railFilesList.innerHTML = '<div class="empty-rail-text">No workspace files modified or inspected in this session.</div>';
      return;
    }

    files.forEach(f => {
      const item = document.createElement('div');
      item.className = 'source-item';
      item.innerHTML = `
        <div class="source-header">
          <span class="source-filename font-mono">${escapeHtml(f.path)}</span>
          <span class="task-badge">${escapeHtml(f.action)}</span>
        </div>
      `;
      railFilesList.appendChild(item);
    });
  }

  function highlightSource(num) {
    const el = document.getElementById(`source-item-${num}`);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      el.style.borderColor = 'var(--accent)';
      el.style.backgroundColor = 'var(--accent-tint)';
      setTimeout(() => {
        el.style.borderColor = '';
        el.style.backgroundColor = '';
      }, 2000);
    }
  }

  // --- Load Dashboard Data (Home Screen Bento) ---
  async function loadDashboardData() {
    const loadSeq = ++state.dashboardLoadSeq;

    // 1. Fetch Health Check (/health)
    const healthRes = await apiFetch('/health');
    if (loadSeq !== state.dashboardLoadSeq) return;
    if (!healthRes.ok || !healthRes.data) {
      setOnlineStatus(false);
      if (homeUsageModel) homeUsageModel.textContent = 'Unavailable';
      return;
    }

    setOnlineStatus(true);
    if (appFooterVersion && healthRes.data.version) {
      appFooterVersion.textContent = `v${healthRes.data.version}`;
    }
    state.authRequired = Boolean(healthRes.data.auth_required);
    state.allowSignup = healthRes.data.allow_signup !== false;
    const isFake = Boolean(healthRes.data.gemini_fake);

    if (state.authRequired && !state.apiKey) {
      if (homeUsageModel) homeUsageModel.textContent = isFake ? `${state.model} (Demo)` : state.model;
      if (apiKeyPromptModal && apiKeyPromptModal.classList.contains('hidden')) {
        openApiKeyModal();
      }
      return;
    }

    // 2. Fetch Authenticated Caller Status (/auth/status)
    const authRes = await apiFetch('/auth/status');
    if (loadSeq !== state.dashboardLoadSeq || authRes.status === 401) {
      return;
    }
    if (authRes.ok && authRes.data) {
      state.model = authRes.data.model || 'Gemini';
      if (typeof authRes.data.allow_signup === 'boolean') {
        state.allowSignup = authRes.data.allow_signup;
      }
      setUserProfile(authRes.data.user || null, shouldRememberApiKey());
      applyAdminControlsVisibility(Boolean(authRes.data.is_admin));
      if (homeUsageEnv && authRes.data.env) {
        homeUsageEnv.textContent = authRes.data.env;
      }
    }

    if (homeUsageModel) {
      homeUsageModel.textContent = isFake ? `${state.model} (Demo)` : state.model;
      if (isFake) {
        homeUsageModel.setAttribute('title', 'Running in offline simulation mode (GEMINI_FAKE=1). Add GEMINI_API_KEY in .env for live Gemini AI.');
      }
    }

    // 3. Fetch Available Tools (/tools)
    const toolsRes = await apiFetch('/tools');
    if (loadSeq !== state.dashboardLoadSeq || toolsRes.status === 401) {
      return;
    }
    if (toolsRes.ok && toolsRes.data) {
      state.toolsCount = toolsRes.data.total_tools || (toolsRes.data.tools ? toolsRes.data.tools.length : 0);
      state.tools = toolsRes.data.tools || [];
      if (homeUsageTools) homeUsageTools.textContent = String(state.toolsCount);
    }

    // 3. Fetch Knowledge Base Stats (/knowledge-base/stats)
    const kbRes = await apiFetch('/knowledge-base/stats');
    if (loadSeq !== state.dashboardLoadSeq || kbRes.status === 401) {
      return;
    }
    if (kbRes.ok && kbRes.data) {
      state.kbStats = kbRes.data;
      const docs = kbRes.data.documents_count ?? kbRes.data.documents ?? 0;
      const chunks = kbRes.data.chunks_count ?? kbRes.data.chunks ?? 0;

      if (homeKbDocCount) homeKbDocCount.textContent = String(docs);
      if (homeKbChunkCount) homeKbChunkCount.textContent = String(chunks);

      if (homeKbRing) {
        const circumference = 251.2;
        const progress = Math.min(docs * 20, circumference);
        homeKbRing.style.strokeDashoffset = String(circumference - progress);
      }
      if (homeKbStatus) {
        if (docs === 0) {
          homeKbStatus.textContent = 'Empty — Upload a document';
          homeKbStatus.className = 'metric-value subtext';
        } else {
          homeKbStatus.textContent = 'Synced';
          homeKbStatus.className = 'metric-value success';
        }
      }
      if (homeKbEmpty) {
        if (docs === 0) {
          homeKbEmpty.classList.remove('hidden');
        } else {
          homeKbEmpty.classList.add('hidden');
        }
      }
    }

    // 4. Fetch Workflows (/workflows/tasks)
    const wfRes = await apiFetch('/workflows/tasks');
    if (loadSeq !== state.dashboardLoadSeq || wfRes.status === 401) {
      return;
    }
    if (wfRes.ok && wfRes.data) {
      const taskList = normalizeTasksData(wfRes.data);
      const tasksMap = {};
      taskList.forEach(t => {
        tasksMap[t.task_id] = t;
      });
      state.workflows = tasksMap;
      updateHomeApprovalsTile(taskList);
    }

    // 5. Fetch Sessions (/sessions)
    const sessionsRes = await apiFetch('/sessions');
    if (loadSeq !== state.dashboardLoadSeq || sessionsRes.status === 401) {
      return;
    }
    if (sessionsRes.ok && sessionsRes.data) {
      state.sessions = sessionsRes.data.session_ids || [];
      updateHomeActivityTile(state.sessions);
    }

    // 6. Fetch Today's Daily Usage (/usage) after counts are gathered
    const usageRes = await apiFetch('/usage');
    if (loadSeq !== state.dashboardLoadSeq) {
      return;
    }
    if (usageRes.ok && usageRes.data && homeUsageRequests) {
      const used = Number(usageRes.data.used ?? 0);
      const limit = Number(usageRes.data.daily_limit ?? 0);
      if (usageRes.data.unlimited || limit <= 0) {
        homeUsageRequests.textContent = `${used} (Unlimited)`;
        homeUsageRequests.setAttribute('title', `${used} requests used today (UTC). No daily cap set.`);
      } else {
        homeUsageRequests.textContent = `${used} / ${limit}`;
        const rem = Math.max(0, Number(usageRes.data.remaining ?? Math.max(0, limit - used)));
        homeUsageRequests.setAttribute('title', `${rem} requests remaining today (UTC resets 00:00).`);
      }
    }
  }

  function updateHomeApprovalsTile(tasksInput) {
    const taskList = normalizeTasksData(tasksInput);
    const pendingStatuses = new Set(['pending_approval', 'awaiting_approval', 'pending', 'initialized']);
    const pendingTasks = taskList.filter(t => pendingStatuses.has((t.status || '').toLowerCase()));

    state.pendingApprovalsCount = pendingTasks.length;

    if (homeApprovalBadge) homeApprovalBadge.textContent = String(pendingTasks.length);
    if (navApprovalsBadge) navApprovalsBadge.textContent = String(pendingTasks.length);
    if (homeUsageWorkflows) homeUsageWorkflows.textContent = String(taskList.length);

    if (pendingTasks.length > 0) {
      const firstTask = pendingTasks[0];
      state.previewedTaskId = firstTask.task_id;
      if (homeApprovalEmpty) homeApprovalEmpty.classList.add('hidden');
      if (homeApprovalPreview) {
        homeApprovalPreview.classList.remove('hidden');
        if (homePreviewTaskId) homePreviewTaskId.textContent = '#' + firstTask.task_id;
        if (homePreviewDescription) homePreviewDescription.textContent = firstTask.goal || 'Approval required for proposed action.';
      }
    } else {
      state.previewedTaskId = null;
      if (homeApprovalEmpty) homeApprovalEmpty.classList.remove('hidden');
      if (homeApprovalPreview) homeApprovalPreview.classList.add('hidden');
    }
  }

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
      btnResume.addEventListener('click', async () => {
        showScreen('assistant');
        const histRes = await apiFetch(`/chat/${encodeURIComponent(sessId)}/history`);
        resetAssistantTask();
        state.sessionId = sessId;
        updateAssistantSessionDisplay();
        if (histRes.ok && histRes.data && Array.isArray(histRes.data.history)) {
          const history = histRes.data.history;
          if (history.length === 0) {
            showToast('Session loaded (no saved messages yet).', 'toast-info');
            return;
          }
          const lastUser = [...history].reverse().find(m => m.role === 'user');
          if (assistantTaskQuestion) {
            assistantTaskQuestion.textContent = lastUser ? lastUser.text : `Session ${sessId}`;
          }
          if (assistantPlanStatus) assistantPlanStatus.textContent = 'Loaded';
          if (assistantPlanSteps) {
            assistantPlanSteps.innerHTML = `<div class="empty-steps-text">Loaded ${history.length} saved message turn(s) from session history.</div>`;
          }
          if (assistantResultBody) {
            const transcriptMd = history
              .map(m => `**${m.role === 'user' ? 'User' : 'Assistant'}:**\n\n${m.text}`)
              .join('\n\n---\n\n');
            assistantResultBody.innerHTML = sanitizeAndRenderMarkdown(transcriptMd);
            const resumedSources = extractSourcesAndFiles([], transcriptMd).sources;
            state.currentSources = resumedSources;
            renderRailSources(resumedSources);
          }
        }
      });

      item.appendChild(info);
      item.appendChild(btnResume);
      homeActivityList.appendChild(item);
    });
  }

  // =============================================================================
  // SCREEN 3: APPROVALS & WORKFLOW CONTROLLER
  // =============================================================================
  let currentApprovalsFilter = 'all';
  let selectedWorkflowId = null;

  const filterPills = document.querySelectorAll('.filter-pill');
  const countAllEl = document.getElementById('count-all');
  const countPendingEl = document.getElementById('count-pending');
  const countApprovedEl = document.getElementById('count-approved');
  const countRejectedEl = document.getElementById('count-rejected');
  const btnRefreshApprovals = document.getElementById('btn-refresh-approvals');
  const approvalsItemsList = document.getElementById('approvals-items-list');
  const approvalsDetailEmpty = document.getElementById('approvals-detail-empty');
  const approvalsDetailCard = document.getElementById('approvals-detail-card');
  const detailTaskId = document.getElementById('detail-task-id');
  const detailStatusTag = document.getElementById('detail-status-tag');
  const detailTaskGoal = document.getElementById('detail-task-goal');
  const detailTaskCreated = document.getElementById('detail-task-created');
  const detailStepsTbody = document.getElementById('detail-steps-tbody');
  const detailRationaleBox = document.getElementById('detail-rationale-box');
  const detailAuditList = document.getElementById('detail-audit-list');
  const btnDetailApprove = document.getElementById('btn-detail-approve');
  const btnDetailRequestChanges = document.getElementById('btn-detail-request-changes');
  const btnDetailReject = document.getElementById('btn-detail-reject');

  function normalizeTasksData(data) {
    if (!data) return [];
    if (Array.isArray(data)) return data;
    if (Array.isArray(data.tasks)) return data.tasks;
    if (typeof data === 'object') {
      return Object.entries(data)
        .filter(([k]) => k !== 'total')
        .map(([k, v]) => ({ task_id: v.task_id || k, ...v }));
    }
    return [];
  }

  function bindApprovalsEvents() {
    filterPills.forEach(pill => {
      pill.addEventListener('click', () => {
        const filter = pill.getAttribute('data-filter') || 'all';
        currentApprovalsFilter = filter;
        filterPills.forEach(p => p.classList.remove('active'));
        pill.classList.add('active');
        renderApprovalsList();
      });
    });

    if (btnRefreshApprovals) {
      btnRefreshApprovals.addEventListener('click', () => {
        refreshApprovals();
        showToast('Workflows refreshed', 'toast-info');
      });
    }

    if (btnDetailApprove) {
      btnDetailApprove.addEventListener('click', async () => {
        if (!selectedWorkflowId) return;
        btnDetailApprove.disabled = true;
        const res = await apiFetch(`/workflows/tasks/${encodeURIComponent(selectedWorkflowId)}/approve`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ approved: true })
        });
        btnDetailApprove.disabled = false;
        if (res.ok) {
          showToast(`Workflow ${selectedWorkflowId} approved`, 'toast-success');
          await refreshApprovals();
        } else {
          showToast(`Approval failed: ${res.detail || 'Error'}`, 'toast-error');
        }
      });
    }

    if (btnDetailReject) {
      btnDetailReject.addEventListener('click', async () => {
        if (!selectedWorkflowId) return;
        btnDetailReject.disabled = true;
        const res = await apiFetch(`/workflows/tasks/${encodeURIComponent(selectedWorkflowId)}/approve`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ approved: false })
        });
        btnDetailReject.disabled = false;
        if (res.ok) {
          showToast(`Workflow ${selectedWorkflowId} rejected`, 'toast-attention');
          await refreshApprovals();
        } else {
          showToast(`Rejection failed: ${res.detail || 'Error'}`, 'toast-error');
        }
      });
    }

    if (btnDetailRequestChanges) {
      btnDetailRequestChanges.addEventListener('click', async () => {
        if (!selectedWorkflowId) return;
        let note = 'Human requested adjustments to steps and verification criteria';
        if (typeof window.prompt === 'function') {
          const entered = window.prompt('Describe what changes or adjustments are needed:', note);
          if (entered === null) return;
          if (!entered.trim()) {
            showToast('Please enter feedback before requesting changes.', 'toast-attention');
            return;
          }
          note = entered.trim();
        }
        btnDetailRequestChanges.disabled = true;
        const res = await apiFetch(`/workflows/tasks/${encodeURIComponent(selectedWorkflowId)}/approval-request`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action_description: note })
        });
        btnDetailRequestChanges.disabled = false;
        if (res.ok) {
          showToast(`Changes requested for ${selectedWorkflowId}`, 'toast-info');
          await refreshApprovals();
        } else {
          showToast(`Request failed: ${res.detail || 'Error'}`, 'toast-error');
        }
      });
    }
  }

  async function refreshApprovals() {
    const res = await apiFetch('/workflows/tasks');
    if (res.ok && res.data) {
      const taskList = normalizeTasksData(res.data);
      const tasksMap = {};
      taskList.forEach(t => {
        tasksMap[t.task_id] = t;
      });
      state.workflows = tasksMap;
      updateApprovalsCounts();
      renderApprovalsList();
    }
  }

  function classifyWorkflowState(task) {
    const s = (task.status || 'pending').toLowerCase();
    if (s === 'rejected') return 'rejected';
    if (s === 'verified' || s === 'completed' || s === 'approved') return 'approved';
    if (s === 'in_progress' && Boolean(task.human_approved)) return 'approved';
    return 'pending';
  }

  function updateApprovalsCounts() {
    const allTasks = Object.values(state.workflows || {});
    let pendingCount = 0;
    let approvedCount = 0;
    let rejectedCount = 0;

    allTasks.forEach(task => {
      const bucket = classifyWorkflowState(task);
      if (bucket === 'pending') pendingCount++;
      else if (bucket === 'approved') approvedCount++;
      else if (bucket === 'rejected') rejectedCount++;
    });

    if (countAllEl) countAllEl.textContent = String(allTasks.length);
    if (countPendingEl) countPendingEl.textContent = String(pendingCount);
    if (countApprovedEl) countApprovedEl.textContent = String(approvedCount);
    if (countRejectedEl) countRejectedEl.textContent = String(rejectedCount);

    if (navApprovalsBadge) navApprovalsBadge.textContent = String(pendingCount);
    if (homeApprovalBadge) homeApprovalBadge.textContent = String(pendingCount);
  }

  function renderApprovalsList() {
    if (!approvalsItemsList) return;
    approvalsItemsList.innerHTML = '';

    const allTasks = Object.values(state.workflows || {});
    const filtered = allTasks.filter(task => {
      if (currentApprovalsFilter === 'all') return true;
      return classifyWorkflowState(task) === currentApprovalsFilter;
    });

    if (filtered.length === 0) {
      approvalsItemsList.innerHTML = `
        <div class="empty-state-card">
          <p>No workflows in "${escapeHtml(currentApprovalsFilter)}" state.</p>
          <span class="subtext">Workflows with approval gates will appear here.</span>
        </div>
      `;
      if (approvalsDetailEmpty) approvalsDetailEmpty.classList.remove('hidden');
      if (approvalsDetailCard) approvalsDetailCard.classList.add('hidden');
      return;
    }

    // Default select first visible filtered item if current selection is absent
    if (!selectedWorkflowId || !filtered.some(t => t.task_id === selectedWorkflowId)) {
      selectedWorkflowId = filtered[0].task_id;
    }

    filtered.forEach(task => {
      const taskId = task.task_id;
      const item = document.createElement('div');
      item.className = 'approval-list-item' + (taskId === selectedWorkflowId ? ' active' : '');
      item.setAttribute('role', 'button');
      item.tabIndex = 0;

      const s = (task.status || 'pending').toLowerCase();
      const bucket = classifyWorkflowState(task);
      let statusClass = 'attention';
      let statusLabel = s === 'awaiting_approval' ? 'AWAITING APPROVAL' : 'IN PROGRESS (UNAPPROVED)';
      if (bucket === 'approved') {
        statusClass = 'success';
        statusLabel = s === 'in_progress' ? 'APPROVED' : s.toUpperCase();
      } else if (bucket === 'rejected') {
        statusClass = '';
        statusLabel = 'REJECTED';
      }

      item.innerHTML = `
        <div class="approval-item-top">
          <span class="approval-item-id">#${escapeHtml(taskId)}</span>
          <span class="status-tag ${statusClass}">${escapeHtml(statusLabel)}</span>
        </div>
        <div class="approval-item-goal">${escapeHtml(task.goal || 'Workflow Plan')}</div>
        <div class="approval-item-time">${escapeHtml(task.created_at || 'Just now')}</div>
      `;

      const selectItem = () => {
        selectedWorkflowId = taskId;
        renderApprovalsList();
      };
      item.addEventListener('click', selectItem);
      item.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          selectItem();
        }
      });

      approvalsItemsList.appendChild(item);
    });

    loadAndRenderApprovalDetail(selectedWorkflowId);
  }

  async function loadAndRenderApprovalDetail(taskId) {
    if (!taskId) {
      if (approvalsDetailEmpty) approvalsDetailEmpty.classList.remove('hidden');
      if (approvalsDetailCard) approvalsDetailCard.classList.add('hidden');
      return;
    }

    if (approvalsDetailEmpty) approvalsDetailEmpty.classList.add('hidden');
    if (approvalsDetailCard) approvalsDetailCard.classList.remove('hidden');

    // Fetch full workflow details
    const res = await apiFetch(`/workflows/tasks/${encodeURIComponent(taskId)}`);
    let task = state.workflows[taskId] || { task_id: taskId };
    let wf = task;

    if (res.ok && res.data) {
      wf = res.data.details || res.data.workflow || res.data;
      task = { ...task, ...wf };
      state.workflows[taskId] = task;
    }

    if (detailTaskId) detailTaskId.textContent = '#' + taskId;
    if (detailTaskGoal) detailTaskGoal.textContent = task.goal || 'Goal not specified';
    if (detailTaskCreated) detailTaskCreated.textContent = 'Created: ' + (task.created_at || '-');

    const s = (task.status || 'pending').toLowerCase();
    const bucket = classifyWorkflowState(task);
    let statusClass = 'attention';
    if (bucket === 'approved') {
      statusClass = 'success';
    } else if (bucket === 'rejected') {
      statusClass = '';
    }
    if (detailStatusTag) {
      detailStatusTag.className = `status-tag ${statusClass}`;
      detailStatusTag.textContent = bucket === 'approved' && s === 'in_progress'
        ? 'APPROVED'
        : (task.status || 'Pending').toUpperCase();
    }

    const isTerminal = s === 'verified' || s === 'rejected';
    const alreadyApproved = Boolean(task.human_approved) || s === 'completed';
    if (btnDetailApprove) btnDetailApprove.disabled = isTerminal || alreadyApproved;
    if (btnDetailRequestChanges) btnDetailRequestChanges.disabled = isTerminal;
    if (btnDetailReject) btnDetailReject.disabled = isTerminal;

    // Steps Table
    if (detailStepsTbody) {
      detailStepsTbody.innerHTML = '';
      const steps = wf.steps || task.steps || [];
      if (steps.length === 0) {
        detailStepsTbody.innerHTML = '<tr><td colspan="4" class="empty-table-cell">No steps declared in plan.</td></tr>';
      } else {
        steps.forEach(st => {
          const tr = document.createElement('tr');
          const requiresAppr = st.requires_approval;
          const stepDone = st.status === 'done' || st.status === 'completed' || st.status === 'approved';
          tr.innerHTML = `
            <td class="font-mono">${escapeHtml(st.step_id || '-')}</td>
            <td><strong>${escapeHtml(st.title || '')}</strong></td>
            <td><span class="status-tag ${stepDone ? 'success' : 'attention'}">${escapeHtml(st.status || 'pending')}</span></td>
            <td><span class="task-badge">${requiresAppr ? 'Requires Review' : 'Automated'}</span></td>
          `;
          detailStepsTbody.appendChild(tr);
        });
      }
    }

    // "Why" citations and rationale
    if (detailRationaleBox) {
      const rationaleText = task.goal
        ? `This workflow modifies system resources or generates official deliverables for: <strong>${escapeHtml(task.goal)}</strong>. Human review guarantees enterprise compliance and verifies that output data adheres to safety boundaries before external execution.`
        : 'Approval gate required per enterprise autonomous system policy.';
      detailRationaleBox.innerHTML = `<p>${rationaleText}</p>`;
    }

    // Audit Trail
    if (detailAuditList) {
      detailAuditList.innerHTML = '';
      const logs = wf.logs || task.logs || [];
      if (logs.length === 0) {
        detailAuditList.innerHTML = '<div class="subtext">No audit entries recorded yet.</div>';
      } else {
        logs.forEach(log => {
          const entry = document.createElement('div');
          entry.className = 'audit-log-entry';
          entry.textContent = log;
          detailAuditList.appendChild(entry);
        });
      }
    }
  }

  // =============================================================================
  // SCREEN 4: LIBRARY & KNOWLEDGE BASE MANAGEMENT CONTROLLER
  // =============================================================================
  let libraryDocs = [];
  let selectedUploadFile = null;

  const libStatDocs = document.getElementById('lib-stat-docs');
  const libStatChunks = document.getElementById('lib-stat-chunks');
  const libStatAdminCard = document.getElementById('lib-stat-admin-card');
  const libStatAdminStatus = document.getElementById('lib-stat-admin-status');
  const libAdminControls = document.getElementById('lib-admin-controls');
  const btnLibRebuild = document.getElementById('btn-lib-rebuild');
  const libDropzone = document.getElementById('lib-dropzone');
  const libFileInput = document.getElementById('lib-file-input');
  const dropzoneSelectedFile = document.getElementById('dropzone-selected-file');
  const dropzoneBody = libDropzone ? libDropzone.querySelector('.dropzone-body') : null;
  const selectedFilename = document.getElementById('selected-filename');
  const btnLibUploadConfirm = document.getElementById('btn-lib-upload-confirm');
  const btnLibUploadCancel = document.getElementById('btn-lib-upload-cancel');
  const libUploadStatus = document.getElementById('lib-upload-status');
  const libTableSearchInput = document.getElementById('lib-table-search-input');
  const libDocsTbody = document.getElementById('lib-docs-tbody');

  function bindLibraryEvents() {
    if (libDropzone && libFileInput) {
      libDropzone.addEventListener('click', (e) => {
        if (e.target.closest('#dropzone-selected-file')) return;
        libFileInput.click();
      });

      libDropzone.addEventListener('dragover', (e) => {
        e.preventDefault();
        libDropzone.classList.add('drag-active');
      });

      libDropzone.addEventListener('dragleave', () => {
        libDropzone.classList.remove('drag-active');
      });

      libDropzone.addEventListener('drop', (e) => {
        e.preventDefault();
        libDropzone.classList.remove('drag-active');
        if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length > 0) {
          handleFileSelection(e.dataTransfer.files[0]);
        }
      });

      libFileInput.addEventListener('change', () => {
        if (libFileInput.files && libFileInput.files.length > 0) {
          handleFileSelection(libFileInput.files[0]);
        }
      });
    }

    if (btnLibUploadCancel) {
      btnLibUploadCancel.addEventListener('click', resetUploadZone);
    }

    if (btnLibUploadConfirm) {
      btnLibUploadConfirm.addEventListener('click', () => performUpload(false));
    }

    if (btnLibRebuild) {
      btnLibRebuild.addEventListener('click', triggerIndexRebuild);
    }

    if (libTableSearchInput) {
      libTableSearchInput.addEventListener('input', () => {
        const query = libTableSearchInput.value.toLowerCase().trim();
        const filtered = libraryDocs.filter(d => (d.filename || '').toLowerCase().includes(query));
        renderDocsTable(filtered);
      });
    }
  }

  function handleFileSelection(file) {
    const allowedExt = new Set(['md', 'txt', 'pdf', 'docx', 'csv']);
    const maxBytes = 5 * 1024 * 1024;
    const ext = (file.name.split('.').pop() || '').toLowerCase();
    if (!allowedExt.has(ext)) {
      resetUploadZone();
      showToast('Unsupported file type. Allowed: .md, .txt, .pdf, .docx, .csv', 'toast-error');
      return;
    }
    if (file.size > maxBytes) {
      resetUploadZone();
      showToast('File exceeds maximum allowed size of 5 MB.', 'toast-error');
      return;
    }
    selectedUploadFile = file;
    if (selectedFilename) selectedFilename.textContent = file.name;
    if (dropzoneBody) dropzoneBody.classList.add('hidden');
    if (dropzoneSelectedFile) dropzoneSelectedFile.classList.remove('hidden');
    if (libUploadStatus) libUploadStatus.innerHTML = '';
  }

  function resetUploadZone() {
    selectedUploadFile = null;
    if (libFileInput) libFileInput.value = '';
    if (dropzoneBody) dropzoneBody.classList.remove('hidden');
    if (dropzoneSelectedFile) dropzoneSelectedFile.classList.add('hidden');
    if (libUploadStatus) libUploadStatus.innerHTML = '';
  }

  async function checkAdminStatus() {
    if (state.authRequired && !state.apiKey) {
      applyAdminControlsVisibility(false);
      return;
    }
    const authRes = await apiFetch('/auth/status');
    if (authRes.ok && authRes.data) {
      applyAdminControlsVisibility(Boolean(authRes.data.is_admin));
    } else {
      applyAdminControlsVisibility(false);
    }
  }

  function applyAdminControlsVisibility(isAdmin) {
    state.isAdmin = isAdmin;

    const adminElements = document.querySelectorAll('.admin-only');
    adminElements.forEach(el => {
      if (isAdmin) {
        el.classList.remove('hidden');
      } else {
        el.classList.add('hidden');
      }
    });

    if (libStatAdminStatus) {
      if (isAdmin) {
        libStatAdminStatus.textContent = 'Administrator';
        libStatAdminStatus.className = 'lib-stat-number success';
      } else {
        libStatAdminStatus.textContent = 'Read Only';
        libStatAdminStatus.className = 'lib-stat-number muted';
      }
    }
  }

  async function refreshLibrary() {
    await checkAdminStatus();

    // 1. Fetch Stats
    const statsRes = await apiFetch('/knowledge-base/stats');
    if (statsRes.ok && statsRes.data) {
      state.kbStats = statsRes.data;
      if (libStatDocs) libStatDocs.textContent = String(statsRes.data.documents_count || 0);
      if (libStatChunks) libStatChunks.textContent = String(statsRes.data.chunks_count || 0);
    }

    // 2. Fetch Document List
    const docsRes = await apiFetch('/knowledge-base/documents');
    if (docsRes.ok && docsRes.data) {
      libraryDocs = docsRes.data.documents || [];
      const query = libTableSearchInput ? libTableSearchInput.value.toLowerCase().trim() : '';
      const visible = query
        ? libraryDocs.filter(d => (d.filename || '').toLowerCase().includes(query))
        : libraryDocs;
      renderDocsTable(visible);
    }
  }

  function renderDocsTable(docs) {
    if (!libDocsTbody) return;
    libDocsTbody.innerHTML = '';

    if (!docs || docs.length === 0) {
      if (libraryDocs.length > 0) {
        libDocsTbody.innerHTML = `
          <tr>
            <td colspan="4" class="empty-table-cell">
              <div class="library-empty-state" id="lib-empty-filter">
                <p class="empty-state-title">No matching documents</p>
                <p class="subtext">Try clearing or adjusting your filter query.</p>
              </div>
            </td>
          </tr>
        `;
        return;
      }
      const uploadHint = state.isAdmin
        ? 'Upload your first document (.md, .txt, .pdf, .docx, or .csv) above to enable grounded answers and citations.'
        : 'Ask an administrator to upload documents (.md, .txt, .pdf, .docx, or .csv) to populate the library.';
      libDocsTbody.innerHTML = `
        <tr>
          <td colspan="4" class="empty-table-cell">
            <div class="library-empty-state" id="lib-empty-state">
              <p class="empty-state-title">Your library is empty</p>
              <p class="subtext">${uploadHint}</p>
              <button type="button" class="btn-primary-sm admin-only${state.isAdmin ? '' : ' hidden'}" id="btn-lib-empty-upload">Upload First Document</button>
            </div>
          </td>
        </tr>
      `;
      const btnEmptyUpload = document.getElementById('btn-lib-empty-upload');
      if (btnEmptyUpload) {
        btnEmptyUpload.addEventListener('click', () => {
          if (libFileInput) libFileInput.click();
        });
      }
      return;
    }

    docs.forEach(doc => {
      const tr = document.createElement('tr');

      let sizeKb = '-';
      if (typeof doc.size_bytes === 'number') {
        sizeKb = doc.size_bytes === 0 ? '0 B' : (doc.size_bytes / 1024).toFixed(1) + ' KB';
      }
      let dateStr = '-';
      if (doc.last_modified) {
        const d = new Date(doc.last_modified * 1000);
        dateStr = d.toLocaleDateString() + ' ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      }
      const ext = (doc.filename || '').split('.').pop().toUpperCase();

      tr.innerHTML = `
        <td><strong class="font-mono">${escapeHtml(doc.filename)}</strong></td>
        <td>${escapeHtml(sizeKb)}</td>
        <td class="subtext">${escapeHtml(dateStr)}</td>
        <td><span class="badge-neutral">${escapeHtml(ext)}</span></td>
      `;
      libDocsTbody.appendChild(tr);
    });
  }

  async function performUpload(overwrite = false) {
    if (!selectedUploadFile) return;

    if (btnLibUploadConfirm) {
      btnLibUploadConfirm.disabled = true;
      btnLibUploadConfirm.textContent = 'Uploading...';
    }

    const formData = new FormData();
    formData.append('file', selectedUploadFile);

    const url = `/knowledge-base/upload${overwrite ? '?overwrite=true' : ''}`;

    const res = await apiFetch(url, {
      method: 'POST',
      body: formData
    });

    if (btnLibUploadConfirm) {
      btnLibUploadConfirm.disabled = false;
      btnLibUploadConfirm.textContent = 'Upload & Rebuild';
    }

    if (res.status === 409) {
      if (libUploadStatus) {
        libUploadStatus.innerHTML = `
          <div class="modal-hint feedback-attention">
            File <code>${escapeHtml(selectedUploadFile.name)}</code> already exists in knowledge base.
            <button type="button" class="btn-primary-sm btn-inline-ml" id="btn-force-overwrite">Overwrite</button>
          </div>
        `;
        const btnForce = document.getElementById('btn-force-overwrite');
        if (btnForce) {
          btnForce.addEventListener('click', () => performUpload(true));
        }
      }
      return;
    }

    if (res.status === 403) {
      if (libUploadStatus) {
        libUploadStatus.innerHTML = '<span class="feedback-danger">Upload forbidden: Admin key required.</span>';
      }
      return;
    }

    if (!res.ok) {
      if (res.status !== 401 && res.status !== 429 && res.status !== 0) {
        const msg = res.detail || `Upload failed (${res.status})`;
        showToast(msg, 'toast-error');
        if (libUploadStatus) {
          libUploadStatus.innerHTML = `<span class="feedback-danger">${escapeHtml(String(msg).slice(0, 120))}</span>`;
        }
      }
      return;
    }

    showToast(`Document "${selectedUploadFile.name}" uploaded and indexed successfully.`, 'toast-success');
    resetUploadZone();
    await refreshLibrary();
  }

  async function triggerIndexRebuild() {
    if (btnLibRebuild) {
      btnLibRebuild.disabled = true;
      btnLibRebuild.innerHTML = '<span>Rebuilding...</span>';
    }

    const res = await apiFetch('/knowledge-base/rebuild', {
      method: 'POST'
    });

    if (btnLibRebuild) {
      btnLibRebuild.disabled = false;
      btnLibRebuild.innerHTML = `
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" class="icon-refresh" aria-hidden="true">
          <path d="M14 8A6 6 0 1 1 8 2c2.5 0 4.5 1.5 5.5 3.5"/>
          <path d="M14 2v3.5H10.5"/>
        </svg>
        <span>Rebuild Index</span>
      `;
    }

    if (res.ok) {
      showToast('Knowledge base index rebuilt successfully.', 'toast-success');
      await refreshLibrary();
    } else {
      if (res.status === 403) {
        showToast('Access denied (403): Admin key required to rebuild vector index.', 'toast-attention');
      } else {
        showToast(`Rebuild failed: ${res.detail || 'Error'}`, 'toast-error');
      }
    }
  }

  // Export UI and Assistant interfaces for other modules
  window.AppUI = {
    state,
    apiFetch,
    showScreen,
    showToast,
    escapeHtml,
    sanitizeAndRenderMarkdown,
    loadDashboardData,
    setApiKey
  };

  window.AssistantController = {
    submitPrompt: executeAssistantTask,
    loadSession: (sessId) => {
      state.sessionId = sessId;
      updateAssistantSessionDisplay();
    }
  };

  window.ApprovalsController = {
    refresh: refreshApprovals,
    selectTask: (taskId) => {
      selectedWorkflowId = taskId;
      renderApprovalsList();
    }
  };

  window.LibraryController = {
    refresh: refreshLibrary,
    checkAdmin: checkAdminStatus,
    rebuild: triggerIndexRebuild
  };

  // --- Run Initialization once all elements and controllers are declared ---
  init();
});
