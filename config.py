from pydantic_settings import BaseSettings
from typing import List
import os

class Settings(BaseSettings):
    google_api_key: str = os.getenv("GOOGLE_API_KEY")
    max_file_size: int = 10 * 1024 * 1024  # 10MB default
    allowed_extensions: List[str] = ["mp3", "wav", "m4a", "ogg"]
    model_name: str = "gemini-2.5-flash"
    audio_model_name: str = "gemini-2.5-flash"
    
    class Config:
        env_file = ".env"

settings = Settings()