from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Optional
import google.generativeai as genai
import os
import uuid
import aiofiles
import asyncio
import json
import re
from dotenv import load_dotenv
from datetime import datetime

# Load environment variables
load_dotenv()

# Initialize FastAPI
app = FastAPI(title="Meeting Analyzer API", version="1.0.0")

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configuration
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
MAX_FILE_SIZE = 1000 * 1024 * 1024  # 10MB
ALLOWED_EXTENSIONS = ["mp3", "wav", "m4a", "ogg"]
UPLOAD_DIR = "uploads"
EXPORT_DIR = "exports"

# Create directories
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(EXPORT_DIR, exist_ok=True)

# Initialize Gemini
if GOOGLE_API_KEY:
    genai.configure(api_key=GOOGLE_API_KEY)
    model = genai.GenerativeModel("gemini-2.5-flash")
    audio_model = genai.GenerativeModel("gemini-2.5-flash")

# Pydantic models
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
    text_file_path: Optional[str] = None
    text_filename: Optional[str] = None

class ExportResponse(BaseModel):
    filename: str
    file_path: str
    message: str

# Helper functions
async def save_upload_file(file: UploadFile) -> str:
    """Save uploaded file and return file path"""
    if not GOOGLE_API_KEY:
        raise HTTPException(400, "Google API key not configured")
    
    # Validate file size
    contents = await file.read()
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(413, "File too large")
    
    # Validate file type
    file_extension = file.filename.split('.')[-1].lower()
    if file_extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, "Invalid file type")
    
    # Generate unique filename
    file_id = str(uuid.uuid4())
    filename = f"{file_id}.{file_extension}"
    file_path = os.path.join(UPLOAD_DIR, filename)
    
    # Save file
    async with aiofiles.open(file_path, 'wb') as f:
        await f.write(contents)
    
    return file_path

async def cleanup_file(file_path: str):
    """Remove temporary file"""
    try:
        if os.path.exists(file_path):
            os.remove(file_path)
    except Exception:
        pass

async def transcribe_audio(audio_path: str) -> str:
    """Transcribe audio file using Gemini"""
    try:
        # Upload file and get transcription
        audio_file = genai.upload_file(audio_path)
        
        # Wait for file to be processed
        while audio_file.state.name == "PROCESSING":
            await asyncio.sleep(1)
            audio_file = genai.get_file(audio_file.name)
        
        if audio_file.state.name == "FAILED":
            raise Exception(f"Audio processing failed: {audio_file.state.name}")
        
        # Generate transcription
        response = audio_model.generate_content([
            "Transcribe this audio meeting recording accurately. Include speaker changes if detectable.",
            audio_file
        ])
        
        # Clean up uploaded file
        genai.delete_file(audio_file.name)
        
        return response.text
        
    except Exception as e:
        raise Exception(f"Transcription failed: {str(e)}")

def parse_json_response(text: str):
    """Extract JSON from Gemini response"""
    # Try to find JSON in the response
    json_match = re.search(r'\{.*\}', text, re.DOTALL)
    if not json_match:
        json_match = re.search(r'\[.*\]', text, re.DOTALL)
    
    if json_match:
        try:
            return json.loads(json_match.group())
        except json.JSONDecodeError:
            pass
    
    # Fallback: return as raw text
    return {"raw_response": text}

async def generate_meeting_analysis(transcription: str) -> dict:
    """Generate meeting minutes and action points"""
    
    # Simple string concatenation approach
    transcription_short = transcription[:15000]
    
    mom_prompt = f"""
    Based on the following meeting transcription, generate comprehensive meeting minutes in JSON format with this exact structure:
    {{
        "summary": "brief overall summary",
        "key_decisions": ["decision1", "decision2"],
        "next_steps": ["step1", "step2"], 
        "participants": ["name1", "name2"]
    }}

    Transcription:
    {transcription_short}
    """
    
    action_points_prompt = f"""
    Extract action points from this meeting transcription. Return as JSON array with this exact structure:
    [
        {{
            "task": "specific actionable task",
            "assignee": "person responsible", 
            "deadline": "timeframe or date",
            "priority": "High/Medium/Low"
        }}
    ]

    Transcription:
    {transcription_short}
    """
    
    try:
        # Generate meeting minutes
        mom_response = model.generate_content(mom_prompt)
        
        # Generate action points
        action_response = model.generate_content(action_points_prompt)
        
        return {
            "transcription": transcription,
            "meeting_minutes": parse_json_response(mom_response.text),
            "action_points": parse_json_response(action_response.text)
        }
        
    except Exception as e:
        raise Exception(f"Analysis generation failed: {str(e)}")

def save_analysis_to_text_file(analysis_result: dict, filename: str = None) -> tuple[str, str]:
    """Save analysis results to a text file and return (file_path, filename)"""
    if not filename:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"meeting_analysis_{timestamp}.txt"
    
    file_path = os.path.join(EXPORT_DIR, filename)
    
    # Extract data from analysis result
    mom = analysis_result.get("meeting_minutes", {})
    action_points = analysis_result.get("action_points", [])
    transcription = analysis_result.get("transcription", "")
    
    # Create formatted text content
    content = f"""
MEETING ANALYSIS REPORT
Generated on: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
{'='*50}

MEETING MINUTES
{'='*50}

SUMMARY:
{mom.get('summary', 'No summary available')}

KEY DECISIONS:
{chr(10).join(f'• {decision}' for decision in mom.get('key_decisions', [])) if mom.get('key_decisions') else '• No key decisions identified'}

NEXT STEPS:
{chr(10).join(f'• {step}' for step in mom.get('next_steps', [])) if mom.get('next_steps') else '• No next steps identified'}

PARTICIPANTS:
{chr(10).join(f'• {participant}' for participant in mom.get('participants', [])) if mom.get('participants') else '• No participants identified'}

{'='*50}
ACTION POINTS
{'='*50}

{chr(10).join(f'ACTION {i+1}:\n• Task: {ap.get("task", "N/A")}\n• Assignee: {ap.get("assignee", "N/A")}\n• Deadline: {ap.get("deadline", "N/A")}\n• Priority: {ap.get("priority", "Medium")}\n' for i, ap in enumerate(action_points)) if action_points else 'No action points identified'}

{'='*50}
TRANSCRIPTION
{'='*50}

{transcription if transcription else 'No transcription available'}

{'='*50}
END OF REPORT
{'='*50}
"""
    
    # Save to file
    with open(file_path, 'w', encoding='utf-8') as f:
        f.write(content)
    
    return file_path, filename

# API endpoints
@app.get("/")
async def root():
    return {"message": "Meeting Analyzer API", "version": "1.0.0"}

@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "meeting-analyzer"}

@app.get("/config")
async def check_config():
    return {
        "has_api_key": bool(GOOGLE_API_KEY),
        "max_file_size": MAX_FILE_SIZE,
        "allowed_extensions": ALLOWED_EXTENSIONS
    }

@app.post("/analyze-meeting", response_model=AnalysisResponse)
async def analyze_meeting(file: UploadFile = File(...)):
    """Complete pipeline: upload, transcribe, analyze, and save to text file"""
    file_path = None
    try:
        # Save uploaded file
        file_path = await save_upload_file(file)
        
        # Step 1: Transcribe audio
        transcription = await transcribe_audio(file_path)
        
        # Step 2: Generate analysis
        analysis = await generate_meeting_analysis(transcription)
        
        # Step 3: Parse and structure response
        mom_data = analysis.get("meeting_minutes", {})
        if isinstance(mom_data, dict):
            meeting_minutes = MeetingMinutes(
                summary=mom_data.get("summary", ""),
                key_decisions=mom_data.get("key_decisions", []),
                next_steps=mom_data.get("next_steps", []),
                participants=mom_data.get("participants", [])
            )
        else:
            meeting_minutes = MeetingMinutes(
                summary=str(mom_data),
                key_decisions=[],
                next_steps=[],
                participants=[]
            )
        
        # Parse action points
        action_data = analysis.get("action_points", [])
        action_points = []
        
        if isinstance(action_data, list):
            for item in action_data:
                if isinstance(item, dict):
                    action_points.append(ActionPoint(
                        task=item.get("task", ""),
                        assignee=item.get("assignee", ""),
                        deadline=item.get("deadline", ""),
                        priority=item.get("priority", "Medium")
                    ))
        
        # Create transcription preview
        transcription_preview = transcription[:200] + "..." if len(transcription) > 200 else transcription
        
        # Step 4: Save to text file automatically
        analysis_for_export = {
            "meeting_minutes": meeting_minutes.dict(),
            "action_points": [ap.dict() for ap in action_points],
            "transcription": transcription
        }
        
        text_file_path, text_filename = save_analysis_to_text_file(analysis_for_export)
        
        return AnalysisResponse(
            meeting_minutes=meeting_minutes,
            action_points=action_points,
            transcription_preview=transcription_preview,
            text_file_path=text_file_path,
            text_filename=text_filename
        )
        
    except Exception as e:
        raise HTTPException(500, f"Analysis failed: {str(e)}")
    finally:
        # Cleanup temporary file
        if file_path:
            await cleanup_file(file_path)

@app.get("/download-text-file/{filename}")
async def download_text_file(filename: str):
    """Download the generated text file"""
    file_path = os.path.join(EXPORT_DIR, filename)
    
    if not os.path.exists(file_path):
        raise HTTPException(404, "File not found")
    
    return FileResponse(
        path=file_path,
        filename=filename,
        media_type='text/plain'
    )

@app.get("/list-text-files")
async def list_text_files():
    """List all generated text files"""
    try:
        files = []
        for filename in os.listdir(EXPORT_DIR):
            if filename.endswith('.txt'):
                file_path = os.path.join(EXPORT_DIR, filename)
                file_stat = os.stat(file_path)
                files.append({
                    "filename": filename,
                    "size": file_stat.st_size,
                    "created": datetime.fromtimestamp(file_stat.st_ctime).strftime("%Y-%m-%d %H:%M:%S")
                })
        
        return {"files": sorted(files, key=lambda x: x["created"], reverse=True)}
    except Exception as e:
        raise HTTPException(500, f"Error listing files: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000, reload=True)