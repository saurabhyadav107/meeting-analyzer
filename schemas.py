from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime

class AudioUploadResponse(BaseModel):
    filename: str
    file_size: int
    message: str

class TranscriptionResponse(BaseModel):
    transcription: str
    duration_seconds: Optional[float] = None

class ActionPoint(BaseModel):
    task: str
    assignee: str
    deadline: str
    priority: str

class MeetingMinutes(BaseModel):
    summary: str
    key_decisions: List[str]
    next_steps: List[str]
    participants: List[str]

class AnalysisResponse(BaseModel):
    meeting_minutes: MeetingMinutes
    action_points: List[ActionPoint]
    transcription_preview: str

class ErrorResponse(BaseModel):
    error: str
    details: Optional[str] = None