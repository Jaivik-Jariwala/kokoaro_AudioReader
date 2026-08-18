import os
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    PROJECT_NAME: str = "AI Reader Backend"
    KOKORO_MODEL_PATH: str = os.getenv("KOKORO_MODEL_PATH", "models/kokoro-v0_19.onnx")
    KOKORO_VOICES_PATH: str = os.getenv("KOKORO_VOICES_PATH", "models/voices.bin")
    ELEVENLABS_API_KEY: str = os.getenv("ELEVENLABS_API_KEY", "")
    KAGGLE_NGROK_URL: str = os.getenv("KAGGLE_NGROK_URL", "")
    
    class Config:
        env_file = ".env"

# We instantiate a mutable instance so we can update settings at runtime via API
settings = Settings()
