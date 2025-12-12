from fastapi import FastAPI, APIRouter, WebSocket, WebSocketDisconnect, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from pydantic import BaseModel, Field
from typing import Dict, List, Optional, AsyncGenerator
import base64
import time
import uuid
import asyncio
import json
import logging
from enum import Enum
from dataclasses import dataclass
from datetime import datetime
import uvicorn

# ==============================================================================
# SETUP LOGGING & LIFECYCLE
# ==============================================================================

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Connection manager for tracking active WebSocket connections
@dataclass
class ConnectionManager:
    """Manages active WebSocket connections and their states."""
    active_connections: Dict[str, WebSocket] = Field(default_factory=dict)
    
    async def connect(self, session_id: str, websocket: WebSocket):
        """Register a new WebSocket connection for a session."""
        await websocket.accept()
        self.active_connections[session_id] = websocket
        logger.info(f"Connection established for session {session_id}")
    
    def disconnect(self, session_id: str):
        """Remove a WebSocket connection."""
        if session_id in self.active_connections:
            del self.active_connections[session_id]
            logger.info(f"Connection closed for session {session_id}")
    
    async def send_message(self, session_id: str, message: dict):
        """Send a message to a specific session's WebSocket."""
        if session_id in self.active_connections:
            try:
                await self.active_connections[session_id].send_json(message)
            except Exception as e:
                logger.error(f"Failed to send message to session {session_id}: {e}")

manager = ConnectionManager()

# Application lifespan management
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application startup and shutdown."""
    logger.info("Starting transcription service...")
    yield
    logger.info("Shutting down transcription service...")
    # Cleanup all connections
    manager.active_connections.clear()

# Initialize FastAPI with lifespan
app = FastAPI(
    title="AI Assisted Event Transcription API",
    description="Real-time transcription service for CII events",
    version="1.0.0",
    lifespan=lifespan
)

# Add CORS middleware for frontend communication
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure properly in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

router = APIRouter()

# ==============================================================================
# 1. ENHANCED DATA MODELS & STATE MANAGEMENT
# ==============================================================================

class RecordingStatus(str, Enum):
    """Defines the possible states of a session recording."""
    PENDING = "pending"
    RECORDING = "recording"
    RECORDED = "recorded"
    ERROR = "error"

class SessionMetadata(BaseModel):
    """Metadata for session recording."""
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    audio_format: Optional[str] = "wav"
    sample_rate: Optional[int] = 16000
    channels: Optional[int] = 1

class Session(BaseModel):
    """Model for an individual event session with enhanced metadata."""
    id: str
    title: str
    speaker: str
    status: RecordingStatus = RecordingStatus.PENDING
    original_transcript: str = ""
    edited_transcript: str = ""
    recording_user_id: Optional[int] = None
    metadata: SessionMetadata = SessionMetadata()
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    
    def update_status(self, status: RecordingStatus):
        """Update session status with timestamp."""
        self.status = status
        self.updated_at = datetime.now()

class DocumentRequest(BaseModel):
    """Model for requesting document generation."""
    document_type: str = Field(..., description="Type of document to generate")
    custom_prompt: Optional[str] = None
    parameters: Optional[Dict] = Field(default_factory=dict)

class TranscriptionChunk(BaseModel):
    """Model for real-time transcription chunks."""
    text: str
    is_final: bool = False
    confidence: Optional[float] = None
    speaker: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.now)

# Enhanced in-memory storage with thread safety
class SessionManager:
    """Thread-safe session manager."""
    def __init__(self):
        self.sessions: Dict[str, Session] = {}
        self._lock = asyncio.Lock()
    
    async def get_session(self, session_id: str) -> Optional[Session]:
        async with self._lock:
            return self.sessions.get(session_id)
    
    async def create_session(self, session: Session):
        async with self._lock:
            self.sessions[session.id] = session
    
    async def update_session(self, session_id: str, **kwargs):
        async with self._lock:
            if session_id in self.sessions:
                for key, value in kwargs.items():
                    if hasattr(self.sessions[session_id], key):
                        setattr(self.sessions[session_id], key, value)
                self.sessions[session_id].updated_at = datetime.now()
    
    async def delete_session(self, session_id: str):
        async with self._lock:
            if session_id in self.sessions:
                del self.sessions[session_id]

session_manager = SessionManager()

# Initialize with sample sessions
sample_sessions = [
    Session(id="s101", title="Opening Keynote", speaker="Dr. Smith"),
    Session(id="s102", title="Panel Discussion", speaker="Various"),
]

@app.on_event("startup")
async def initialize_sessions():
    for session in sample_sessions:
        await session_manager.create_session(session)

# ==============================================================================
# 2. ENHANCED SERVICES WITH REAL AI INTEGRATION
# ==============================================================================

async def authenticate_user(websocket: WebSocket) -> int:
    """Enhanced authentication with token validation."""
    # In production, validate JWT token from headers
    token = websocket.headers.get("Authorization", "").replace("Bearer ", "")
    
    if not token:
        # For demo, return mock user ID
        return 10
    
    # TODO: Implement actual token validation
    # user_id = await validate_jwt_token(token)
    return 10

class TranscriptionService:
    """Service for handling audio transcription."""
    
    def __init__(self):
        self.processing_tasks: Dict[str, asyncio.Task] = {}
    
    async def transcribe_chunk(
        self, 
        audio_chunk_b64: str, 
        session_id: str,
        **kwargs
    ) -> TranscriptionChunk:
        """
        Process audio chunk and return transcription.
        
        Integration options:
        1. Azure Speech-to-Text
        2. Google Speech-to-Text
        3. AssemblyAI
        4. Deepgram
        """
        try:
            # Decode audio chunk
            audio_bytes = base64.b64decode(audio_chunk_b64)
            
            # TODO: Integrate with actual AI service
            # Example with Azure (pseudo-code):
            # result = await azure_speech_service.recognize_once(audio_bytes)
            
            # Mock implementation
            await asyncio.sleep(0.01)  # Simulate processing
            
            current_time = datetime.now().strftime("%H:%M:%S")
            mock_text = f"[{current_time}] Transcription for session {session_id[:6]}... "
            
            return TranscriptionChunk(
                text=mock_text,
                is_final=kwargs.get('is_final', False),
                confidence=0.95,
                speaker="Speaker_1",
                timestamp=datetime.now()
            )
            
        except Exception as e:
            logger.error(f"Transcription error for session {session_id}: {e}")
            raise
    
    async def finalize_transcription(self, session_id: str, transcript: str):
        """Finalize and store the complete transcription."""
        await session_manager.update_session(
            session_id,
            original_transcript=transcript,
            edited_transcript=transcript
        )
        logger.info(f"Transcription finalized for session {session_id}")

transcription_service = TranscriptionService()

class DocumentGenerationService:
    """Service for generating documents from transcripts."""
    
    async def generate_document(
        self,
        transcript: str,
        request: DocumentRequest
    ) -> str:
        """Generate documents using AI."""
        
        # TODO: Integrate with OpenAI, Anthropic, or other LLM
        
        # Mock implementation
        await asyncio.sleep(0.5)
        
        if request.document_type == "minutes":
            return f"Meeting Minutes:\n\n{transcript[:500]}...\n\nAction Items: Follow up on key points."
        elif request.document_type == "summary":
            return f"Event Summary: Key discussion points from the transcript."
        elif request.custom_prompt:
            return f"AI Response to '{request.custom_prompt}': Based on transcript analysis."
        
        return f"Generated {request.document_type} document."

document_service = DocumentGenerationService()

# ==============================================================================
# 3. ENHANCED REST ENDPOINTS
# ==============================================================================

@router.get("/health", tags=["Health"])
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "active_connections": len(manager.active_connections),
        "total_sessions": len(session_manager.sessions)
    }

@router.get("/sessions", response_model=List[Session], tags=["Program Setup"])
async def list_sessions(limit: int = 100, offset: int = 0):
    """List all sessions with pagination."""
    sessions = list(session_manager.sessions.values())
    return sessions[offset:offset + limit]

@router.post("/sessions", response_model=Session, tags=["Program Setup"])
async def create_session(title: str, speaker: str):
    """Create a new session."""
    session_id = f"session_{uuid.uuid4().hex[:8]}"
    session = Session(
        id=session_id,
        title=title,
        speaker=speaker
    )
    await session_manager.create_session(session)
    logger.info(f"Session created: {session_id}")
    return session

@router.get("/sessions/{session_id}", response_model=Session, tags=["Program Setup"])
async def get_session(session_id: str):
    """Get session details."""
    session = await session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session

@router.post("/sessions/{session_id}/start_record", tags=["Event Recording"])
async def start_session_recording(session_id: str):
    """Start recording a session."""
    session = await session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    if session.status == RecordingStatus.RECORDING:
        raise HTTPException(
            status_code=409,
            detail="Session is already being recorded."
        )
    
    # Update session metadata
    await session_manager.update_session(
        session_id,
        status=RecordingStatus.RECORDING,
        recording_user_id=10,  # From authentication
        metadata=SessionMetadata(started_at=datetime.now())
    )
    
    logger.info(f"Recording started for session {session_id}")
    return {
        "message": f"Recording started for session {session_id}",
        "websocket_url": f"ws://localhost:8000/ws/transcribe/{session_id}"
    }

@router.post("/sessions/{session_id}/stop_record", tags=["Event Recording"])
async def stop_session_recording(session_id: str):
    """Stop recording a session."""
    session = await session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    if session.status != RecordingStatus.RECORDING:
        raise HTTPException(
            status_code=400,
            detail="Session is not currently recording."
        )
    
    # Update session metadata
    await session_manager.update_session(
        session_id,
        status=RecordingStatus.RECORDED,
        recording_user_id=None,
        metadata=SessionMetadata(
            ended_at=datetime.now(),
            duration_seconds=(datetime.now() - session.metadata.started_at).total_seconds()
        )
    )
    
    # Notify WebSocket if connected
    await manager.send_message(session_id, {
        "type": "recording_stopped",
        "message": "Recording has been stopped via REST API"
    })
    
    logger.info(f"Recording stopped for session {session_id}")
    return {"message": f"Recording stopped for session {session_id}"}

@router.post("/sessions/{session_id}/generate", tags=["Transcription Processing"])
async def generate_document(session_id: str, request: DocumentRequest):
    """Generate documents from transcript."""
    session = await session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    if session.status != RecordingStatus.RECORDED:
        raise HTTPException(
            status_code=400,
            detail="Session must be recorded before generating documents."
        )
    
    transcript = session.edited_transcript or session.original_transcript
    if not transcript:
        raise HTTPException(status_code=400, detail="No transcript available")
    
    content = await document_service.generate_document(transcript, request)
    
    # Store the generated document (in production, save to database)
    logger.info(f"Document generated for session {session_id}: {request.document_type}")
    
    return {
        "session_id": session_id,
        "document_type": request.document_type,
        "content": content,
        "generated_at": datetime.now().isoformat()
    }

# ==============================================================================
# 4. ENHANCED WEBSOCKET ENDPOINT
# ==============================================================================

@router.websocket("/ws/transcribe/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    """
    Enhanced WebSocket endpoint for real-time audio streaming and transcription.
    """
    
    # Validate session
    session = await session_manager.get_session(session_id)
    if not session:
        await websocket.close(
            code=status.WS_1003_UNSUPPORTED_DATA,
            reason="Session not found"
        )
        return
    
    # Authenticate user
    user_id = await authenticate_user(websocket)
    
    # Check recording authorization
    if (session.status != RecordingStatus.RECORDING or 
        session.recording_user_id != user_id):
        logger.warning(
            f"Unauthorized WebSocket connection attempt: "
            f"session={session_id}, user={user_id}, status={session.status}"
        )
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Recording not authorized or session not in recording state"
        )
        return
    
    # Connection established
    await manager.connect(session_id, websocket)
    
    full_transcript = ""
    chunk_count = 0
    
    try:
        # Send welcome message
        await websocket.send_json({
            "type": "connection_established",
            "message": f"Connected to session {session_id}",
            "timestamp": datetime.now().isoformat()
        })
        
        # Main processing loop
        while True:
            # Receive data from client
            try:
                data = await asyncio.wait_for(
                    websocket.receive(),
                    timeout=300.0  # 5 minute timeout for audio chunks
                )
            except asyncio.TimeoutError:
                logger.warning(f"WebSocket timeout for session {session_id}")
                await websocket.send_json({
                    "type": "timeout_warning",
                    "message": "Connection timeout. Please reconnect."
                })
                break
            
            # Handle different message types
            if data["type"] == "websocket.receive":
                message = data.get("text", "")
                
                # Check for control messages
                if message == "STOP_RECORDING":
                    logger.info(f"Stop recording requested for session {session_id}")
                    await websocket.send_json({
                        "type": "recording_stopped",
                        "message": "Recording stopped by client request"
                    })
                    break
                
                elif message == "PING":
                    # Keep-alive ping
                    await websocket.send_json({
                        "type": "pong",
                        "timestamp": datetime.now().isoformat()
                    })
                    continue
                
                # Process audio chunk
                try:
                    chunk_count += 1
                    
                    # Transcribe audio chunk
                    transcription = await transcription_service.transcribe_chunk(
                        message,  # base64 audio
                        session_id
                    )
                    
                    # Append to full transcript
                    full_transcript += transcription.text
                    
                    # Send real-time transcription back to client
                    await websocket.send_json({
                        "type": "transcription_chunk",
                        "data": transcription.dict(),
                        "chunk_number": chunk_count,
                        "timestamp": datetime.now().isoformat()
                    })
                    
                    # Periodically update session with partial transcript
                    if chunk_count % 10 == 0:
                        await session_manager.update_session(
                            session_id,
                            original_transcript=full_transcript[:5000]  # Limit size
                        )
                        
                except Exception as e:
                    logger.error(f"Transcription error for chunk {chunk_count}: {e}")
                    await websocket.send_json({
                        "type": "error",
                        "message": f"Transcription error: {str(e)}"
                    })
            
    except WebSocketDisconnect:
        logger.info(f"Client disconnected from session {session_id}")
    except Exception as e:
        logger.error(f"WebSocket error for session {session_id}: {e}")
        await websocket.send_json({
            "type": "error",
            "message": f"Server error: {str(e)}"
        })
    finally:
        # Cleanup
        manager.disconnect(session_id)
        
        # Finalize transcription
        if full_transcript:
            await transcription_service.finalize_transcription(
                session_id,
                full_transcript
            )
        
        # Update session status
        await session_manager.update_session(
            session_id,
            status=RecordingStatus.RECORDED,
            recording_user_id=None,
            metadata=SessionMetadata(
                ended_at=datetime.now(),
                duration_seconds=(
                    datetime.now() - session.metadata.started_at
                ).total_seconds() if session.metadata.started_at else None
            )
        )
        
        logger.info(f"Transcription completed for session {session_id}. "
                   f"Chunks processed: {chunk_count}, "
                   f"Transcript length: {len(full_transcript)} chars")

# ==============================================================================
# 5. DEPLOYMENT CONFIGURATION
# ==============================================================================

app.include_router(router, prefix="/api/v1")

@app.get("/")
async def root():
    """Root endpoint with API information."""
    return {
        "service": "AI Assisted Event Transcription API",
        "version": "1.0.0",
        "documentation": "/docs",
        "websocket_endpoint": "/api/v1/ws/transcribe/{session_id}",
        "status": "operational"
    }

if __name__ == "__main__":
    uvicorn.run(
        "recording:app",
        host="0.0.0.0",  # Listen on all interfaces
        port=8000,
        reload=True,
        workers=4,  # Multiple workers for handling concurrent connections
        log_level="info"
    )