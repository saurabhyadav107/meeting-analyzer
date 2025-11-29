import google.generativeai as genai
from config import settings
import asyncio
import aiofiles
from typing import Optional
import os

class GeminiClient:
    def __init__(self):
        genai.configure(api_key=settings.google_api_key)
        self.model = genai.GenerativeModel(settings.model_name)
        self.audio_model = genai.GenerativeModel(settings.audio_model_name)

    async def transcribe_audio(self, audio_path: str) -> str:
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
            response = self.audio_model.generate_content([
                "Transcribe this audio meeting recording accurately. Include speaker changes if detectable.",
                audio_file
            ])
            
            # Clean up uploaded file
            genai.delete_file(audio_file.name)
            
            return response.text
            
        except Exception as e:
            raise Exception(f"Transcription failed: {str(e)}")

    async def generate_meeting_analysis(self, transcription: str) -> dict:
        """Generate meeting minutes and action points"""
        
        mom_prompt = """
        Based on the following meeting transcription, generate comprehensive meeting minutes in JSON format with this exact structure:
        {
            "summary": "brief overall summary",
            "key_decisions": ["decision1", "decision2"],
            "next_steps": ["step1", "step2"],
            "participants": ["name1", "name2"]
        }
        
        Transcription:
        {transcription}
        """
        
        action_points_prompt = """
        Extract action points from this meeting transcription. Return as JSON array with this exact structure:
        [
            {
                "task": "specific actionable task",
                "assignee": "person responsible",
                "deadline": "timeframe or date",
                "priority": "High/Medium/Low"
            }
        ]
        
        Transcription:
        {transcription}
        """
        
        try:
            # Generate meeting minutes
            mom_response = self.model.generate_content(
                mom_prompt.format(transcription=transcription[:15000])  # Limit context
            )
            
            # Generate action points
            action_response = self.model.generate_content(
                action_points_prompt.format(transcription=transcription[:15000])
            )
            
            return {
                "meeting_minutes": self._parse_json_response(mom_response.text),
                "action_points": self._parse_json_response(action_response.text)
            }
            
        except Exception as e:
            raise Exception(f"Analysis generation failed: {str(e)}")

    def _parse_json_response(self, text: str) -> dict:
        """Extract JSON from Gemini response"""
        import json
        import re
        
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