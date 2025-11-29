from fastapi import APIRouter, UploadFile, File, HTTPException, BackgroundTasks
from audio_service import AudioService
from analysis_service import AnalysisService
from schemas import (
    AudioUploadResponse, 
    AnalysisResponse, 
    ErrorResponse
)
import os

router = APIRouter()
audio_service = AudioService()
analysis_service = AnalysisService()

@router.post("/upload-audio", response_model=AudioUploadResponse)
async def upload_audio(file: UploadFile = File(...)):
    """Upload audio file for processing"""
    try:
        file_path, filename = await audio_service.save_upload_file(file)
        return AudioUploadResponse(
            filename=filename,
            file_size=os.path.getsize(file_path),
            message="Audio file uploaded successfully"
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Upload failed: {str(e)}")

@router.post("/analyze-meeting", response_model=AnalysisResponse)
async def analyze_meeting(file: UploadFile = File(...)):
    """Complete pipeline: upload, transcribe, analyze"""
    file_path = None
    try:
        # Save uploaded file
        file_path, _ = await audio_service.save_upload_file(file)
        
        # Analyze meeting
        result = await analysis_service.analyze_meeting(file_path)
        
        return result
        
    except Exception as e:
        raise HTTPException(500, f"Analysis failed: {str(e)}")
    finally:
        # Cleanup temporary file
        if file_path:
            await audio_service.cleanup_file(file_path)

@router.get("/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "service": "meeting-analyzer"}