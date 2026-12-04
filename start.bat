@echo off
setlocal enabledelayedexpansion
title Enterprise AI Employee - Launcher

echo ========================================================
echo       Enterprise AI Employee - Customer Launcher        
echo ========================================================
echo.

:: 1. Verify Python Installation
where python >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python was not found in your PATH.
    echo Please install Python 3.10+ from https://www.python.org/
    echo Make sure to check "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

:: 2. Check for .env file
if not exist ".env" (
    echo [INFO] No .env file found. Creating from .env.example...
    copy .env.example .env >nul
    echo [ACTION REQUIRED] Please edit .env to add your GEMINI_API_KEY.
    echo.
)

:: 3. Check for virtual environment
if not exist ".venv" (
    echo [INFO] Creating Python virtual environment...
    python -m venv .venv
    if %ERRORLEVEL% neq 0 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
    call .venv\Scripts\activate.bat
    echo [INFO] Installing required dependencies...
    pip install -r requirements.txt
    if %ERRORLEVEL% neq 0 (
        echo [ERROR] Failed to install Python dependencies.
        pause
        exit /b 1
    )
) else (
    call .venv\Scripts\activate.bat
)

:: 4. Ensure APP_API_KEY exists in .env (generated once with secrets.token_urlsafe(32))
python -c "from pathlib import Path; from run import ensure_env_api_key; ensure_env_api_key(Path('.env'), Path('.env.example'))"
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Failed to prepare .env / APP_API_KEY.
    pause
    exit /b 1
)

:: 5. Resolve configured port from .env / CLI args and launch browser
for /f %%p in ('python -c "import sys; from run import parse_args; print(parse_args(sys.argv[1:]).port)" %*') do set APP_PORT=%%p
if "%APP_PORT%"=="" set APP_PORT=8000

echo.
echo [INFO] Starting Enterprise AI Employee server...
echo [INFO] Web UI available at: http://127.0.0.1:%APP_PORT%
echo.

start "" cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:%APP_PORT%"

:: 6. Run Server (binds to 127.0.0.1 by default; pass --host/--port explicitly or set in .env)
python run.py %*
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Server exited unexpectedly.
    pause
)
