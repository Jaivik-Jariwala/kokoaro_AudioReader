@echo off
echo =======================================================================
echo 🚀 Kokoro AudioReader - One-Shot Setup Script
echo =======================================================================
echo.

:: Check for Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ❌ Python is not installed or not in PATH. Please install Python 3.10+ and try again.
    pause
    exit /b 1
)

:: Check for Node
node --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ❌ Node.js is not installed or not in PATH. Please install Node.js and try again.
    pause
    exit /b 1
)

echo 📦 1. Setting up Python Virtual Environment (backend/venv)...
if not exist "backend\venv" (
    python -m venv backend\venv
    echo  - Virtual environment created.
) else (
    echo  - Virtual environment already exists. Skipping creation.
)

echo.
echo 📦 2. Installing Python dependencies...
call backend\venv\Scripts\activate.bat
pip install -r backend\requirements.txt
if %errorlevel% neq 0 (
    echo ❌ Failed to install Python packages.
    pause
    exit /b 1
)

echo.
echo 📦 3. Downloading Kokoro TTS ONNX models...
python backend\download_models.py
if %errorlevel% neq 0 (
    echo ❌ Failed to download models.
    pause
    exit /b 1
)

echo.
echo 📦 4. Installing Next.js Frontend dependencies...
cd frontend
call npm install
if %errorlevel% neq 0 (
    echo ❌ Failed to install Node packages.
    pause
    exit /b 1
)
cd ..

echo.
echo =======================================================================
echo 🎉 SETUP COMPLETED SUCCESSFULY!
echo =======================================================================
echo.
echo To run the application:
echo 1. Start the backend:
echo    cd backend
echo    ..\venv\Scripts\activate
echo    uvicorn app.main:app --host 127.0.0.1 --port 8000
echo.
echo 2. Start the frontend:
echo    cd frontend
echo    npm run dev
echo.
pause
