#!/usr/bin/env python3
import os
import sys
import subprocess
import shutil

# Color formatting for terminal output
class Colors:
    HEADER = '\033[95m'
    OKBLUE = '\033[94m'
    OKGREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    ENDC = '\033[0m'
    BOLD = '\033[1m'

def log_info(msg):
    print(f"{Colors.OKBLUE}[INFO]{Colors.ENDC} {msg}")

def log_success(msg):
    print(f"{Colors.OKGREEN}[SUCCESS]{Colors.ENDC} {msg}")

def log_warn(msg):
    print(f"{Colors.WARNING}[WARNING]{Colors.ENDC} {msg}")

def log_error(msg):
    print(f"{Colors.FAIL}[ERROR]{Colors.ENDC} {msg}")

def check_command(cmd):
    """Check if a system command is available."""
    return shutil.which(cmd) is not None

def run_command(args, cwd=None, shell=False):
    """Run a system command and return status."""
    try:
        subprocess.check_call(args, cwd=cwd, shell=shell)
        return True
    except subprocess.CalledProcessError as e:
        log_error(f"Command failed: {' '.join(args) if isinstance(args, list) else args}")
        return False

def main():
    print(f"{Colors.HEADER}{Colors.BOLD}======================================================================={Colors.ENDC}")
    print(f"{Colors.HEADER}{Colors.BOLD}🚀 Kokoro AudioReader - Project Setup & Bootstrap{Colors.ENDC}")
    print(f"{Colors.HEADER}{Colors.BOLD}======================================================================={Colors.ENDC}\n")

    # 1. Prerequisite Checks
    log_info("Running prerequisite checks...")
    if sys.version_info < (3, 10):
        log_error("Python 3.10 or higher is required.")
        sys.exit(1)
        
    if not check_command("node") or not check_command("npm"):
        log_error("Node.js and npm are required. Please install them and try again.")
        sys.exit(1)
        
    log_success("Prerequisites satisfied (Python & Node.js found).")
    print()

    # 2. Setup Python Virtual Environment
    venv_dir = os.path.join("backend", "venv")
    log_info(f"Setting up Python virtual environment in {venv_dir}...")
    
    if not os.path.exists(venv_dir):
        # Run python -m venv backend/venv
        if not run_command([sys.executable, "-m", "venv", venv_dir]):
            log_error("Failed to create Python virtual environment.")
            sys.exit(1)
        log_success("Virtual environment created.")
    else:
        log_info("Virtual environment already exists. Skipping creation.")

    # Determine pip and python path inside virtualenv
    is_windows = os.name == "nt"
    if is_windows:
        venv_python = os.path.join(venv_dir, "Scripts", "python.exe")
        venv_pip = os.path.join(venv_dir, "Scripts", "pip.exe")
    else:
        venv_python = os.path.join(venv_dir, "bin", "python")
        venv_pip = os.path.join(venv_dir, "bin", "pip")

    print()
    # 3. Install Python requirements
    log_info("Installing backend dependencies...")
    reqs_path = os.path.join("backend", "requirements.txt")
    if not run_command([venv_pip, "install", "-r", reqs_path]):
        log_error("Failed to install Python dependencies.")
        sys.exit(1)
    log_success("Backend dependencies installed successfully.")

    print()
    # 4. Download ONNX Models
    log_info("Downloading Kokoro TTS ONNX model files...")
    download_script = os.path.join("backend", "download_models.py")
    if not run_command([venv_python, download_script]):
        log_error("Failed to download Kokoro models.")
        sys.exit(1)
    log_success("Kokoro model files are ready.")

    print()
    # 5. Install Node dependencies
    log_info("Installing Next.js frontend dependencies (npm install)...")
    frontend_dir = "frontend"
    # Run npm install inside frontend directory
    if not run_command(["npm", "install"], cwd=frontend_dir, shell=is_windows):
        log_error("Failed to install frontend dependencies.")
        sys.exit(1)
    log_success("Frontend dependencies installed successfully.")

    # Completed
    print(f"\n{Colors.HEADER}{Colors.BOLD}======================================================================={Colors.ENDC}")
    print(f"{Colors.OKGREEN}{Colors.BOLD}🎉 BOOTSTRAP AND SETUP COMPLETED SUCCESSFULLY!{Colors.ENDC}")
    print(f"{Colors.HEADER}{Colors.BOLD}======================================================================={Colors.ENDC}\n")
    
    print("To run the application locally:")
    print(f"\n{Colors.BOLD}1. Start the Backend Server (FastAPI):{Colors.ENDC}")
    if is_windows:
        print("   cd backend")
        print("   .\\venv\\Scripts\\activate")
        print("   uvicorn app.main:app --host 127.0.0.1 --port 8000")
    else:
        print("   cd backend")
        print("   source venv/bin/activate")
        print("   uvicorn app.main:app --host 127.0.0.1 --port 8000")
        
    print(f"\n{Colors.BOLD}2. Start the Frontend Server (Next.js):{Colors.ENDC}")
    print("   cd frontend")
    print("   npm run dev")
    print("\nThen open your browser to: http://localhost:3000")

if __name__ == "__main__":
    main()
