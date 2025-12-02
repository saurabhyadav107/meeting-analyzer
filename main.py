import os
import uuid
import aiofiles
import asyncio
import json
import re
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Optional
import google.generativeai as genai
from dotenv import load_dotenv
from datetime import datetime
from docx import Document
from docx.shared import Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
from docx.enum.style import WD_STYLE_TYPE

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
    #key_decisions: List[str]
    #next_steps: List[str]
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
    actual_fileName = os.path.splitext(file.filename)
    filename = f"{actual_fileName[0]}.{file_extension}"
    file_path = os.path.join(UPLOAD_DIR, filename)
    
    # Save file
    async with aiofiles.open(file_path, 'wb') as f:
        await f.write(contents)
    
    return file_path, actual_fileName[0]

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
            "Create an accurate transcript of this meeting audio. Remove filler words and hesitations such as um, uh, you know, like, kinda, sorta, and anything similar. No summaries. No extra commentary. Only the cleaned transcript.",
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
    transcription_short = transcription
    
    mom_prompt = f"""
        Generate a summary from the transcription below.
        Produce a **valid JSON object only**, following this exact structure:
        {{
            "summary": "An overview of what was covered with key points made by each speaker.",           
            "participants": ["List of participants mentioned or clearly implied."]
        }}

        Use clear, direct language. If some fields are not explicitly stated in the transcription, infer them reasonably—but never invent unrealistic details.
        Transcription:
        {transcription_short}
        """


    action_points_prompt = f"""
        Identify all action items, follow-ups, and commitments mentioned in the meeting transcript.

        Return ONLY a JSON array. No notes, no explanations, no extra text.
        Each element must use this structure exactly:

        [
          {{
            "task": "Clear description of the action",
            "assignee": "Person responsible or 'Not specified'",
            "deadline": "Exact date, timeframe, or 'Not specified'",
            "priority": "High | Medium | Low"
          }}
        ]

        Rules:
        - Break down broad responsibilities into specific, actionable tasks.
        - Do not infer details that aren’t stated or strongly implied.
        - If any field is unclear or missing, set it to 'Not specified'.
        - Keep wording concise, direct, and easy to understand.

        Meeting transcript:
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

# async def generate_meeting_analysis(transcription: str) -> dict:
#     """Generate meeting minutes and action points"""
    
#     # Simple string concatenation approach
#     transcription_short = transcription[:15000]
    
#     mom_prompt = f"""
# Generate clear, accurate meeting minutes based strictly on the transcript.

# Return ONLY a JSON object in this structure:
# {{
#   "summary": "short, factual overview of what was discussed",
#   "next_steps": ["specific follow-up points in order of importance"],
#   "participants": ["names mentioned in the transcript"]
# }}

# Guidelines:
# - Do not invent details. If something isn’t in the transcript, leave it out.
# - Keep the summary crisp and focused.
# - List only actionable next steps.
# - Include participants only if they are explicitly mentioned.

# Transcript:
# {transcription_short}
# """

    
#     action_points_prompt = f"""
# Extract clear, actionable tasks from the meeting transcript.

# Return ONLY a JSON array in this format:
# [
#   {{
#     "task": "what needs to be done",
#     "assignee": "who will do it (or null if not specified)",
#     "deadline": "date or timeframe (or null if not mentioned)",
#     "priority": "High | Medium | Low"
#   }}
# ]

# Rules:
# - Infer reasonable deadlines or assignees only if they are strongly implied.
# - Skip anything that isn’t an actual action item.
# - Keep tasks short and precise.

# Transcript:
# {transcription_short}
# """

    
#     try:
#         # Generate meeting minutes
#         mom_response = model.generate_content(mom_prompt)
        
#         # Generate action points
#         action_response = model.generate_content(action_points_prompt)
        
#         return {
#             "transcription": transcription,
#             "meeting_minutes": parse_json_response(mom_response.text),
#             "action_points": parse_json_response(action_response.text)
#         }
        
#     except Exception as e:
#         raise Exception(f"Analysis generation failed: {str(e)}")

def save_analysis_to_word_file(analysis_result: dict, filename: str = None) -> tuple[str, str]:
    """Save analysis results to a Word document and return (file_path, filename)"""
    if not filename:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{filename}.docx"
    else:
        filename = f"{filename}.docx"
    
    file_path = os.path.join(EXPORT_DIR, filename)
    
    # Extract data from analysis result
    mom = analysis_result.get("meeting_minutes", {})
    action_points = analysis_result.get("action_points", [])
    transcription = analysis_result.get("transcription", "")
    
    # Create a new Document
    doc = Document()
    
    # Set up styles
    style = doc.styles['Normal']
    font = style.font
    font.name = 'Arial'
    font.size = Pt(11)
    
    # Title
    title = doc.add_heading(name, 0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    
    # Date
    date_para = doc.add_paragraph(f'Generated on: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')
    date_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    date_para.runs[0].bold = True
    
    doc.add_paragraph()  # Add spacing
    
    # MEETING MINUTES SECTION
    doc.add_heading('MEETING MINUTES', level=1)
    
    # Summary
    doc.add_heading('Summary:', level=2)
    summary_para = doc.add_paragraph(mom.get('summary', 'No summary available'))
    
    # Key Decisions
    # doc.add_heading('Key Decisions', level=2)
    # if mom.get('key_decisions'):
    #     for decision in mom.get('key_decisions', []):
    #         decision_para = doc.add_paragraph(decision, style='List Bullet')
    # else:
    #     doc.add_paragraph('No key decisions identified', style='List Bullet')
    
    # Next Steps
    # doc.add_heading('Next Steps', level=2)
    # if mom.get('next_steps'):
    #     for step in mom.get('next_steps', []):
    #         step_para = doc.add_paragraph(step, style='List Bullet')
    # else:
    #     doc.add_paragraph('No next steps identified', style='List Bullet')
    
    # Participants
    doc.add_heading('Participants', level=2)
    if mom.get('participants'):
        for participant in mom.get('participants', []):
            participant_para = doc.add_paragraph(participant, style='List Bullet')
    else:
        doc.add_paragraph('No participants identified', style='List Bullet')
    
    doc.add_page_break()  # Page break before action points
    
    # ACTION POINTS SECTION
    doc.add_heading('ACTION POINTS', level=1)
    
    if action_points:
        for i, ap in enumerate(action_points, 1):
            # Action point heading
            action_heading = doc.add_heading(f'Action Point {i}', level=2)
            
            # Create a table for action point details
            table = doc.add_table(rows=4, cols=2)
            table.style = 'Light Grid Accent 1'
            
            # Table headers and data
            table.cell(0, 0).text = 'Task'
            table.cell(0, 1).text = ap.get("task", "N/A")
            
            table.cell(1, 0).text = 'Assignee'
            table.cell(1, 1).text = ap.get("assignee", "N/A")
            
            table.cell(2, 0).text = 'Deadline'
            table.cell(2, 1).text = ap.get("deadline", "N/A")
            
            table.cell(3, 0).text = 'Priority'
            priority_cell = table.cell(3, 1)
            priority_cell.text = ap.get("priority", "Medium")
            
            # Color code priority
            priority = ap.get("priority", "").lower()
            if priority == 'high':
                for paragraph in priority_cell.paragraphs:
                    for run in paragraph.runs:
                        run.font.color.rgb = RGBColor(255, 0, 0)  # Red
            elif priority == 'medium':
                for paragraph in priority_cell.paragraphs:
                    for run in paragraph.runs:
                        run.font.color.rgb = RGBColor(255, 165, 0)  # Orange
            
            doc.add_paragraph()  # Add spacing between action points
    else:
        doc.add_paragraph('No action points identified', style='List Bullet')
    
    doc.add_page_break()  # Page break before transcription
    
    # TRANSCRIPTION SECTION
    doc.add_heading('MEETING TRANSCRIPTION', level=1)
    
    if transcription:
        # Split transcription into paragraphs for better formatting
        paragraphs = transcription.split('\n')
        for para in paragraphs:
            if para.strip():  # Only add non-empty paragraphs
                transcription_para = doc.add_paragraph(para.strip())
                transcription_para.style = doc.styles['Normal']
    else:
        doc.add_paragraph('No transcription available')
    
    # Save the document
    doc.save(file_path)
    
    return file_path, filename

# @app.post("/analyze-meeting", response_model=AnalysisResponse)
# async def analyze_meeting(file: UploadFile = File(...)):
#     """Complete pipeline: upload, transcribe, analyze, and save to Word document"""
#     file_path = None
#     try:
#         # Save uploaded file
#         file_path = await save_upload_file(file)
        
#         # Step 1: Transcribe audio
#         transcription = await transcribe_audio(file_path)
        
#         # Step 2: Generate analysis
#         analysis = await generate_meeting_analysis(transcription)
        
#         # Step 3: Parse and structure response
#         mom_data = analysis.get("meeting_minutes", {})
#         if isinstance(mom_data, dict):
#             meeting_minutes = MeetingMinutes(
#                 summary=mom_data.get("summary", ""),
#                 key_decisions=mom_data.get("key_decisions", []),
#                 #next_steps=mom_data.get("next_steps", []),
#                 participants=mom_data.get("participants", [])
#             )
#         else:
#             meeting_minutes = MeetingMinutes(
#                 summary=str(mom_data),
#                 key_decisions=[],
#                 #next_steps=[],
#                 participants=[]
#             )
        
#         # Parse action points
#         action_data = analysis.get("action_points", [])
#         action_points = []
        
#         if isinstance(action_data, list):
#             for item in action_data:
#                 if isinstance(item, dict):
#                     action_points.append(ActionPoint(
#                         task=item.get("task", ""),
#                         assignee=item.get("assignee", ""),
#                         deadline=item.get("deadline", ""),
#                         priority=item.get("priority", "Medium")
#                     ))
        
#         # Create transcription preview
#         transcription_preview = transcription
        
#         # Step 4: Save to Word document automatically
#         analysis_for_export = {
#             "meeting_minutes": meeting_minutes.dict(),
#             "action_points": [ap.dict() for ap in action_points],
#             "transcription": transcription
#         }
        
#         # Use Word document instead of text file
#         word_file_path, word_filename = save_analysis_to_word_file(analysis_for_export)
        
#         return AnalysisResponse(
#             meeting_minutes=meeting_minutes,
#             action_points=action_points,
#             transcription_preview=transcription_preview,
#             text_file_path=word_file_path,  # Now points to Word doc
#             text_filename=word_filename     # Now has .docx extension
#         )
        
#     except Exception as e:
#         raise HTTPException(500, f"Analysis failed: {str(e)}")
#     finally:
#         # Cleanup temporary file
#         if file_path:
#             await cleanup_file(file_path)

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
        file_path,filename = await save_upload_file(file)
        
        # Step 1: Transcribe audio
        transcription = await transcribe_audio(file_path)
        
        # Step 2: Generate analysis
        analysis = await generate_meeting_analysis(transcription)
        # Step 3: Parse and structure response
        mom_data = analysis.get("meeting_minutes", {})
        if isinstance(mom_data, dict):
            meeting_minutes = MeetingMinutes(
                summary=mom_data.get("summary", ""),
                #key_decisions=mom_data.get("key_decisions", []),
                #next_steps=mom_data.get("next_steps", []),
                participants=mom_data.get("participants", [])
            )
        else:
            meeting_minutes = MeetingMinutes(
                summary=str(mom_data),
                #key_decisions=[],
                #next_steps=[],
                participants=[]
            )
        
        # Parse action points
        action_data = analysis.get("action_points", [])
        action_points = []
        raw = action_data["raw_response"]

        # Remove the code fences
        clean_json = (
            raw.replace("```json", "")
               .replace("```", "")
               .strip()
        )

        # Convert to Python list
        import json
        action_items = json.loads(clean_json)
        
        if isinstance(action_items, list):
            for item in action_items:
                if isinstance(item, dict):
                    action_points.append(ActionPoint(
                        task=item.get("task", ""),
                        assignee=item.get("assignee", ""),
                        deadline=item.get("deadline", ""),
                        priority=item.get("priority", "Medium")
                    ))
        
        # Create transcription preview
        transcription_preview = transcription
        
        # Step 4: Save to text file automatically
        analysis_for_export = {
            "meeting_minutes": meeting_minutes.dict(),
            "action_points": [ap.dict() for ap in action_points],
            "transcription": transcription
        }
        
        text_file_path, text_filename = save_analysis_to_word_file(analysis_for_export,filename=filename)
        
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

@app.get("/download-word-file/{filename}")
async def download_word_file(filename: str):
    """Download the generated Word document"""
    file_path = os.path.join(EXPORT_DIR, filename)
    
    if not os.path.exists(file_path):
        raise HTTPException(404, "File not found")
    
    return FileResponse(
        path=file_path,
        filename=filename,
        media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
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
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)