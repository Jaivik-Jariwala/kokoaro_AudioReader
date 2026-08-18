import json
import os
from fastapi import APIRouter
from pydantic import BaseModel
from app.core.config import settings

router = APIRouter()

# Path to persist the config across backend restarts
CONFIG_JSON_PATH = os.path.join(os.path.dirname(__file__), "../../../../config.json")
CONFIG_JSON_PATH = os.path.normpath(CONFIG_JSON_PATH)

def _load_persisted_config():
    """Load persisted config from disk and apply to settings on startup."""
    try:
        if os.path.exists(CONFIG_JSON_PATH):
            with open(CONFIG_JSON_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            url = data.get("kaggle_ngrok_url", "")
            if url:
                settings.KAGGLE_NGROK_URL = url
                print(f"[Config] Loaded persisted KAGGLE_NGROK_URL from {CONFIG_JSON_PATH}")
    except Exception as e:
        print(f"[Config] Warning: Could not load persisted config: {e}")

def _save_persisted_config():
    """Persist current settings to disk."""
    try:
        data = {"kaggle_ngrok_url": settings.KAGGLE_NGROK_URL}
        with open(CONFIG_JSON_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        print(f"[Config] Saved config to {CONFIG_JSON_PATH}")
    except Exception as e:
        print(f"[Config] Warning: Could not persist config: {e}")

# Load on import (i.e., on backend startup)
_load_persisted_config()


class ConfigUpdate(BaseModel):
    kaggle_ngrok_url: str


@router.post("/")
def update_config(config: ConfigUpdate):
    settings.KAGGLE_NGROK_URL = config.kaggle_ngrok_url
    _save_persisted_config()
    return {
        "status": "success",
        "message": "Config updated and persisted.",
        "kaggle_ngrok_url": settings.KAGGLE_NGROK_URL
    }


@router.get("/")
def get_config():
    return {"kaggle_ngrok_url": settings.KAGGLE_NGROK_URL}
