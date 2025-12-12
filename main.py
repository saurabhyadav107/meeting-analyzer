import os
import uuid
import aiofiles
import asyncio
import json
import re
from fastapi import FastAPI, UploadFile, File, HTTPException, Form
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
ALLOWED_EXTENSIONS = ["mp3", "wav", "m4a", "ogg", "mp4"]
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
    summary1: str
    summary2: str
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
            "Create a precise cleaned transcript of the meeting audio. Remove filler words and hesitations such as um, uh, you know, like, kinda, sorta, repeated phrases, false starts, and anything similar. Preserve all meaningful sentences exactly as spoken and keep the original order. Do not summarize, rephrase, interpret, or add commentary. Do not produce lists, formatting, or analysis. Output only the cleaned transcript as plain text in paragraphs.",
            audio_file
        ])

        
        # Clean up uploaded file
        genai.delete_file(audio_file.name)
        
        return response.text
        
    except Exception as e:
        raise Exception(f"Transcription failed: {str(e)}")

def parse_json_response_act(text: str):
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

def parse_json_response(result_text: str) -> dict:
    # result_text might come wrapped in a list
    if isinstance(result_text, list):
        result_text = result_text[0]

    # Remove backticks, code fences, markdown
    cleaned = re.sub(r"```([^`]*)```", r"\1", result_text, flags=re.DOTALL)
    cleaned = cleaned.replace("```json", "").replace("```", "").strip()

    # Try direct JSON parse first
    try:
        return json.loads(cleaned)
    except:
        pass

    # If that fails, extract the JSON object substring manually
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        json_str = match.group(0)
        try:
            return json.loads(json_str)
        except json.JSONDecodeError:
            return {"raw_response": result_text}
    # print("No JSON object found. Raw output:")
    # print(cleaned)
    # return {}

async def generate_meeting_analysis(transcription: str) -> dict:
    """Generate meeting minutes and action points"""
    
    # Simple string concatenation approach
    transcription_short = transcription
    
    mom_prompt = f"""
        Generate a summary from the transcription below.
        Produce a **valid JSON object only**, following this exact structure:
        {{
            "summary1": "An overview of what was covered with key points made by each speaker in well-structured paragraphs.",
            "summary2": "An overview of what was covered with key points made by each speaker given as bullet points.",,        
            "participants": ["List of participants mentioned or clearly implied."]
        }}

        STRICT RULES:
            1. "summary2" **must be a single string**, never an array, never a list, never nested JSON.
            2. Bullet formatting inside summary2 must follow this exact pattern:
               - **Speaker Name:**
                   - point 1
                   - point 2
               - **Another Speaker:**
                   - point 1
            3. Do NOT wrap summary2 inside arrays.
            4. Do NOT return Markdown blocks or code fences.
            5. Do NOT include trailing commas.
            6. Do NOT include any unescaped double quotes inside the values. If needed, replace with single quotes.
            7. Only return valid JSON. No explanations or text outside the JSON.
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
            "action_points": parse_json_response_act(action_response.text)
        }
        
    except Exception as e:
        raise Exception(f"Analysis generation failed: {str(e)}")


def save_analysis_to_word_file(
        Title: str,
    analysis_result: dict,
    filename: str = None,
    dateandtime: str = None,
    venue: str = None
) -> tuple[str, str]:

    from docx import Document
    from docx.shared import Pt, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    import os
    from datetime import datetime

    File_name = filename or "Meeting Report"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    if not filename:
        filename = f"Meeting_{timestamp}.docx"
    else:
        filename = f"{filename}.docx"

    file_path = os.path.join(EXPORT_DIR, filename)

    mom = analysis_result.get("meeting_minutes", {})
    action_points = analysis_result.get("action_points", [])
    transcription = analysis_result.get("transcription", "")

    doc = Document()

    # Base style
    style = doc.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(11)

    # MAIN HEADING
    title = doc.add_heading(Title, level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # SUBHEADING
    sub = doc.add_paragraph("Meeting Analysis")
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.runs[0].bold = True
    sub.runs[0].font.size = Pt(14)

    doc.add_paragraph()

    # DATE & TIME + VENUE SECTION
    if dateandtime:
        dt_para = doc.add_paragraph()
        dt_para.add_run("Date: ").bold = True
        dt_para.add_run(dateandtime)

    if venue:
        venue_para = doc.add_paragraph()
        venue_para.add_run("Place: ").bold = True
        venue_para.add_run(venue)

    doc.add_paragraph()

    # PARTICIPANTS
    doc.add_heading("Participants", level=1)
    participants = mom.get("participants")

    if participants:
        for p in participants:
            doc.add_paragraph(p, style="List Bullet")
    else:
        doc.add_paragraph("No participants identified", style="List Bullet")

    doc.add_paragraph()

    # MEETING MINUTES
    doc.add_heading("Meeting Minutes", level=1)

    summary1 = mom.get("summary1", "No summary available")

    para = doc.add_paragraph()
    run_label = para.add_run("Summary option1:  ")
    run_label.bold = True
    para.add_run(summary1)

    doc.add_paragraph()

    # Second Summary
    summary2 = mom.get("summary2", "No summary available")

    doc.add_heading("Summary Option 2", level=2)

    lines = [l for l in summary2.split("\n") if l.strip()]

    bold_pattern = re.compile(r"\*\*(.*?)\*\*")   # matches **bold**

    for line in lines:
        raw = line.rstrip()

        # Count leading spaces → nesting level
        leading_spaces = len(line) - len(line.lstrip())

        if leading_spaces >= 8:
            style = "List Bullet 3"
        elif leading_spaces >= 4:
            style = "List Bullet 2"
        else:
            style = "List Bullet"

        # Strip leading markdown bullets (- or •)
        clean_text = raw.lstrip("-• ").strip()

        # Create paragraph
        p = doc.add_paragraph(style=style)

        # Process bold segments
        pos = 0
        for match in bold_pattern.finditer(clean_text):
            start, end = match.span()

            # Normal text before bold
            if start > pos:
                p.add_run(clean_text[pos:start])

            # Bold text
            bold_text = match.group(1)
            run = p.add_run(bold_text)
            run.bold = True

            pos = end

        # Remaining normal text after last bold
        if pos < len(clean_text):
            p.add_run(clean_text[pos:])

    doc.add_paragraph()

    # ACTION POINTS
    doc.add_heading("Action Points", level=1)

    if action_points:
        # Table with Sr.No + Task + Assignee + Deadline + Priority
        table = doc.add_table(rows=1, cols=5)
        table.style = "Light Grid Accent 1"

        hdr = table.rows[0].cells
        hdr[0].text = "Sr. No."
        hdr[1].text = "Task"
        hdr[2].text = "Assignee"
        hdr[3].text = "Deadline"
        hdr[4].text = "Priority"

        for idx, ap in enumerate(action_points, start=1):
            if isinstance(ap, dict):
                task = ap.get("task", "")
                assignee = ap.get("assignee", "")
                deadline = ap.get("deadline", "")
                priority = ap.get("priority", "Medium")
            else:
                task = ap.task
                assignee = ap.assignee
                deadline = ap.deadline
                priority = ap.priority

            row = table.add_row().cells

            row[0].text = str(idx)
            row[1].text = task
            row[2].text = assignee
            row[3].text = deadline
            row[4].text = priority

            # priority color
            priority_lower = priority.lower()
            for paragraph in row[4].paragraphs:
                for run in paragraph.runs:
                    if priority_lower == "high":
                        run.font.color.rgb = RGBColor(255, 0, 0)
                    elif priority_lower == "medium":
                        run.font.color.rgb = RGBColor(255, 165, 0)
                    else:
                        run.font.color.rgb = RGBColor(0, 128, 0)

            # spacing between rows
            doc.add_paragraph(" ")

    else:
        doc.add_paragraph("No action points identified", style="List Bullet")

    doc.add_page_break()

    # TRANSCRIPTION
    doc.add_heading("Meeting Transcription", level=1)

    if transcription:
        for para in transcription.split("\n"):
            if para.strip():
                doc.add_paragraph(para.strip())
    else:
        doc.add_paragraph("No transcription available")

    doc.save(file_path)

    return file_path, filename

def clean_llm_json(text: str) -> str:
    # remove code fences
    text = text.replace("```json", "").replace("```", "").strip()

    # remove ANY trailing commas before } or ]
    text = re.sub(r",\s*([}\]])", r"\1", text)

    # ensure proper quotes around keys
    text = re.sub(r"(\w+):", r'"\1":', text)

    # remove BOM or stray unicode
    text = text.encode("utf-8", "ignore").decode()

    return text


def safe_json_loads(text: str):
    cleaned = clean_llm_json(text)
    try:
        return json.loads(cleaned)
    except Exception as e:
        raise ValueError(f"JSON still invalid after cleaning: {e}\n\nCLEANED TEXT:\n{cleaned}")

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
async def analyze_meeting(
    Title: str = Form(...),
    file: UploadFile = File(...),
    dateandtime: str = Form(None),
    venue: str = Form(None)
):
    """Complete pipeline: upload, transcribe, analyze, and save to text file"""
    file_path = None
    try:
        file_path,filename = await save_upload_file(file)
        transcription = await transcribe_audio(file_path)
        analysis = await generate_meeting_analysis(transcription)
        mom_data = analysis.get("meeting_minutes", {})

        if isinstance(mom_data, dict) and "raw_response" in mom_data:
            raw1 = mom_data["raw_response"]
            clean_json = clean_llm_json(raw1)
            parsed1 = safe_json_loads(clean_json)

            meeting_minutes = MeetingMinutes(
                summary1=parsed1.get("summary1", ""),
                summary2=parsed1.get("summary2", ""),
                participants=parsed1.get("participants", []),
            )

        elif isinstance(mom_data, dict):
            meeting_minutes = MeetingMinutes(
                summary1=mom_data.get("summary1", ""),
                summary2=mom_data.get("summary2", ""),
                participants=mom_data.get("participants", []),
            )

        else:
            meeting_minutes = MeetingMinutes(
                summary1=str(mom_data),
                summary2=str(mom_data),
                participants=[],
            )

        action_data = analysis.get("action_points", [])
        action_points = []

        try:
            if isinstance(action_data, dict) and "raw_response" in action_data:
                raw = action_data["raw_response"]

                clean_json = (
                    raw.replace("```json", "")
                       .replace("```", "")
                       .strip()
                )

                import json
                parsed = json.loads(clean_json)

                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict):
                            action_points.append(ActionPoint(
                                task=item.get("task", ""),
                                assignee=item.get("assignee", ""),
                                deadline=item.get("deadline", ""),
                                priority=item.get("priority", "Medium")
                            ))

            elif isinstance(action_data, list):
                for item in action_data:
                    if isinstance(item, dict):
                        action_points.append(ActionPoint(
                            task=item.get("task", ""),
                            assignee=item.get("assignee", ""),
                            deadline=item.get("deadline", ""),
                            priority=item.get("priority", "Medium")
                        ))

        except Exception as e:
            print("Error parsing action points:", e)
            action_points = []
        
        transcription_preview = transcription

        analysis_result = {
            "meeting_minutes": meeting_minutes.dict(),
            "action_points": [ap.dict() for ap in action_points],
            "transcription": transcription
        }
        
        text_file_path, text_filename = save_analysis_to_word_file(Title=Title, analysis_result=analysis_result, filename=filename,dateandtime=dateandtime,venue=venue,)
        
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