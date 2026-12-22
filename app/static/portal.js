document.addEventListener('DOMContentLoaded', () => {
  const SESSION_STORAGE_KEY = 'enterprise_ai_api_key';
  const REMEMBER_PREF_KEY = 'enterprise_ai_remember_key';
  const USER_PROFILE_KEY = 'enterprise_ai_user_profile';
  const THEME_KEY = 'enterprise_ai_theme';

  const themeToggle = document.getElementById('portal-theme-toggle');
  const activeSessionBox = document.getElementById('portal-active-session');
  const sessionSummary = document.getElementById('portal-session-summary');
  const btnPortalSignOut = document.getElementById('btn-portal-signout');
  const tabButtons = document.querySelectorAll('[data-portal-tab]');

  const signInForm = document.getElementById('portal-signin-form');
  const signInEmail = document.getElementById('portal-signin-email');
  const signInPassword = document.getElementById('portal-signin-password');
  const btnToggleSignInPw = document.getElementById('btn-toggle-portal-signin-pw');
  const btnPortalSignIn = document.getElementById('btn-portal-signin');

  const signUpForm = document.getElementById('portal-signup-form');
  const signUpDisabledNote = document.getElementById('portal-signup-disabled-note');
  const signUpName = document.getElementById('portal-signup-name');
  const signUpEmail = document.getElementById('portal-signup-email');
  const signUpPassword = document.getElementById('portal-signup-password');
  const signUpConfirm = document.getElementById('portal-signup-confirm');
  const btnToggleSignUpPw = document.getElementById('btn-toggle-portal-signup-pw');
  const btnPortalSignUp = document.getElementById('btn-portal-signup');

  const rememberCheckbox = document.getElementById('portal-remember-checkbox');
  const errorBox = document.getElementById('portal-error');
  const successBox = document.getElementById('portal-success');
  const anonLink = document.getElementById('portal-anon-link');

  function applyTheme(theme) {
    const clean = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', clean);
    try {
      localStorage.setItem(THEME_KEY, clean);
    } catch (_err) {
      // ignore storage failure
    }
  }

  function loadStoredToken() {
    try {
      return (
        sessionStorage.getItem(SESSION_STORAGE_KEY) ||
        localStorage.getItem(SESSION_STORAGE_KEY) ||
        ''
      ).trim();
    } catch (_err) {
      return '';
    }
  }

  function saveCredentials(token, userProfile, remember) {
    const cleanToken = String(token || '').trim();
    try {
      if (cleanToken) {
        sessionStorage.setItem(SESSION_STORAGE_KEY, cleanToken);
        if (remember) {
          localStorage.setItem(SESSION_STORAGE_KEY, cleanToken);
          localStorage.setItem(REMEMBER_PREF_KEY, 'true');
        } else {
          localStorage.removeItem(SESSION_STORAGE_KEY);
          localStorage.setItem(REMEMBER_PREF_KEY, 'false');
        }
      } else {
        sessionStorage.removeItem(SESSION_STORAGE_KEY);
        localStorage.removeItem(SESSION_STORAGE_KEY);
      }

      if (userProfile) {
        const serialized = JSON.stringify(userProfile);
        sessionStorage.setItem(USER_PROFILE_KEY, serialized);
        if (remember) {
          localStorage.setItem(USER_PROFILE_KEY, serialized);
        } else {
          localStorage.removeItem(USER_PROFILE_KEY);
        }
      } else {
        sessionStorage.removeItem(USER_PROFILE_KEY);
        localStorage.removeItem(USER_PROFILE_KEY);
      }
    } catch (_err) {
      // ignore storage errors
    }
  }

  function showError(msg) {
    if (successBox) successBox.classList.add('hidden');
    if (errorBox) {
      errorBox.textContent = msg;
      errorBox.classList.remove('hidden');
    }
  }

  function showSuccess(msg) {
    if (errorBox) errorBox.classList.add('hidden');
    if (successBox) {
      successBox.textContent = msg;
      successBox.classList.remove('hidden');
    }
  }

  function clearFeedback() {
    if (errorBox) errorBox.classList.add('hidden');
    if (successBox) successBox.classList.add('hidden');
  }

  function switchTab(mode) {
    const target = mode === 'signup' ? 'signup' : 'signin';
    clearFeedback();
    tabButtons.forEach((btn) => {
      const active = btn.getAttribute('data-portal-tab') === target;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    if (signInForm) signInForm.classList.toggle('hidden', target !== 'signin');
    if (signUpForm) signUpForm.classList.toggle('hidden', target !== 'signup');
  }

  function bindPasswordToggle(btn, input) {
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

  async function inspectServerAndExistingSession() {
    try {
      const healthRes = await fetch('/health');
      if (healthRes.ok) {
        const healthData = await healthRes.json();
        if (!healthData.auth_required && anonLink) {
          anonLink.classList.remove('hidden');
        }
        if (healthData.allow_signup === false) {
          if (signUpDisabledNote) signUpDisabledNote.classList.remove('hidden');
          if (btnPortalSignUp) btnPortalSignUp.disabled = true;
        }
      }
    } catch (_err) {
      // keep default state cleanly
    }

    const existingToken = loadStoredToken();
    if (!existingToken) return;

    try {
      const statusRes = await fetch('/auth/status', {
        headers: { 'Authorization': 'Bearer ' + existingToken }
      });
      if (statusRes.ok) {
        const statusData = await statusRes.json();
        saveCredentials(existingToken, statusData.user || null, rememberCheckbox ? rememberCheckbox.checked : true);
        if (activeSessionBox && sessionSummary) {
          if (statusData.user && statusData.user.full_name) {
            sessionSummary.textContent = `Signed in as ${statusData.user.full_name} (${statusData.user.email})`;
          } else {
            sessionSummary.textContent = 'Signed in to your workspace';
          }
          activeSessionBox.classList.remove('hidden');
        }
      } else if (statusRes.status === 401) {
        saveCredentials('', null, true);
      }
    } catch (_err) {
      // ignore transient check failures
    }
  }

  // Initialize theme & remember state
  try {
    applyTheme(localStorage.getItem(THEME_KEY) || 'light');
    if (rememberCheckbox) {
      rememberCheckbox.checked = localStorage.getItem(REMEMBER_PREF_KEY) !== 'false';
    }
  } catch (_err) {
    applyTheme('light');
  }

  if (themeToggle) {
    themeToggle.addEventListener('click', () => {
      const current = document.documentElement.getAttribute('data-theme') || 'light';
      applyTheme(current === 'dark' ? 'light' : 'dark');
    });
  }

  tabButtons.forEach((btn) => {
    btn.addEventListener('click', () => {
      switchTab(btn.getAttribute('data-portal-tab'));
    });
  });

  bindPasswordToggle(btnToggleSignInPw, signInPassword);
  bindPasswordToggle(btnToggleSignUpPw, signUpPassword);

  // Initial mode from URL path or ?mode=
  const urlMode = new URLSearchParams(window.location.search).get('mode');
  if (urlMode === 'signup' || window.location.pathname === '/signup') {
    switchTab('signup');
  } else {
    switchTab('signin');
  }

  if (btnPortalSignOut) {
    btnPortalSignOut.addEventListener('click', async () => {
      const token = loadStoredToken();
      if (token) {
        try {
          await fetch('/auth/logout', {
            method: 'POST',
            headers: { 'Authorization': 'Bearer ' + token }
          });
        } catch (_err) {
          // clear local session regardless
        }
      }
      saveCredentials('', null, true);
      if (activeSessionBox) activeSessionBox.classList.add('hidden');
      showSuccess('Signed out successfully.');
    });
  }

  if (signInForm) {
    signInForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearFeedback();
      const email = (signInEmail ? signInEmail.value : '').trim().toLowerCase();
      const password = signInPassword ? signInPassword.value : '';
      if (!email || !password) {
        showError('Please enter both your email address and password.');
        return;
      }

      btnPortalSignIn.disabled = true;
      btnPortalSignIn.textContent = 'Signing In...';
      try {
        const res = await fetch('/auth/signin', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email, password })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          showError(data.detail || `Sign in failed (${res.status}).`);
          return;
        }
        const remember = rememberCheckbox ? rememberCheckbox.checked : true;
        saveCredentials(data.access_token, data.user || null, remember);
        showSuccess(`Welcome back, ${(data.user && data.user.full_name) || email}! Opening dashboard...`);
        window.location.assign('/dashboard');
      } catch (err) {
        showError('Unable to connect to the server: ' + err.message);
      } finally {
        btnPortalSignIn.disabled = false;
        btnPortalSignIn.textContent = 'Sign In & Open Dashboard';
      }
    });
  }

  if (signUpForm) {
    signUpForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      clearFeedback();
      const full_name = (signUpName ? signUpName.value : '').trim();
      const email = (signUpEmail ? signUpEmail.value : '').trim().toLowerCase();
      const password = signUpPassword ? signUpPassword.value : '';
      const confirm = signUpConfirm ? signUpConfirm.value : '';

      if (full_name.length < 2) {
        showError('Please enter your full name (at least 2 characters).');
        return;
      }
      if (!email || !email.includes('@')) {
        showError('Please enter a valid email address.');
        return;
      }
      if (password.length < 8) {
        showError('Password must be at least 8 characters long.');
        return;
      }
      if (password !== confirm) {
        showError('Passwords do not match.');
        return;
      }

      btnPortalSignUp.disabled = true;
      btnPortalSignUp.textContent = 'Creating Account...';
      try {
        const res = await fetch('/auth/signup', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ full_name, email, password })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          const detail = Array.isArray(data.detail)
            ? data.detail.map((d) => d.msg).join('; ')
            : (data.detail || `Sign up failed (${res.status}).`);
          showError(detail);
          return;
        }
        const remember = rememberCheckbox ? rememberCheckbox.checked : true;
        saveCredentials(data.access_token, data.user || null, remember);
        showSuccess(`Account created for ${full_name}! Opening dashboard...`);
        window.location.assign('/dashboard');
      } catch (err) {
        showError('Unable to connect to the server: ' + err.message);
      } finally {
        btnPortalSignUp.disabled = false;
        btnPortalSignUp.textContent = 'Create Account';
      }
    });
  }

  inspectServerAndExistingSession();
});
