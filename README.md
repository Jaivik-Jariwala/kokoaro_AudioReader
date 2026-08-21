# Kokoro AudioReader

A web-based EPUB Audio Reader utilizing the Kokoro TTS (ONNX) engine on the backend and Next.js on the frontend.

## Quick Setup (Cross-Platform)

Run the professional Python setup script in the root directory to bootstrap the entire project automatically:
```bash
python setup.py
```
It will automatically:
1. Create the Python virtual environment (`backend/venv`).
2. Install all Python dependencies.
3. Download the Kokoro TTS ONNX model files.
4. Install all frontend Next.js Node packages.

Once completed, follow the run instructions below to start the servers.

## How to Run Locally

### 1. Run the Backend (FastAPI)
1. Open a terminal and navigate to the `backend` directory:
   ```bash
   cd backend
   ```
2. Activate the Python virtual environment:
   ```bash
   .\venv\Scripts\activate
   ```
3. Download the TTS model files (if you haven't already):
   ```bash
   python download_models.py
   ```
4. Start the FastAPI server:
   ```bash
   uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

### 2. Run the Frontend (Next.js)
1. Open a second terminal and navigate to the `frontend` directory:
   ```bash
   cd frontend
   ```
2. Install dependencies:
   ```bash
   npm install
   ```
3. Start the development server:
   ```bash
   npm run dev
   ```

Once both servers are running, open your browser and navigate to **`http://localhost:3000`** to use the application.
