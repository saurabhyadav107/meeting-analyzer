from gemini_client import GeminiClient
from schemas import AnalysisResponse, MeetingMinutes, ActionPoint
from typing import List, Dict, Any

class AnalysisService:
    def __init__(self):
        self.gemini_client = GeminiClient()

    async def analyze_meeting(self, audio_path: str) -> AnalysisResponse:
        """Main analysis pipeline"""
        
        # Step 1: Transcribe audio
        transcription = await self.gemini_client.transcribe_audio(audio_path)
        
        # Step 2: Generate analysis
        analysis = await self.gemini_client.generate_meeting_analysis(transcription)
        
        # Step 3: Parse and structure response
        return self._structure_response(analysis, transcription)

    def _structure_response(self, analysis: Dict[str, Any], transcription: str) -> AnalysisResponse:
        """Convert raw analysis to structured response"""
        
        # Parse meeting minutes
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
        
        return AnalysisResponse(
            meeting_minutes=meeting_minutes,
            action_points=action_points,
            transcription_preview=transcription_preview
        )