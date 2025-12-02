import streamlit as st
import requests
import os
import json
from datetime import datetime

# Configuration
API_BASE_URL = os.getenv("API_URL", "http://localhost:8000")

def init_session_state():
    if "analysis_result" not in st.session_state:
        st.session_state.analysis_result = None
    if "uploaded_file" not in st.session_state:
        st.session_state.uploaded_file = None

def analyze_audio(file):
    """Send audio file to FastAPI for analysis"""
    try:
        files = {"file": (file.name, file.getvalue(), file.type)}
        response = requests.post(f"{API_BASE_URL}/analyze-meeting", files=files)
        
        if response.status_code == 200:
            result  = response.json()
            st.session_state.uploaded_file_content = file.getvalue()
            st.session_state.uploaded_file_name = file.name
            st.session_state.full_transcription = result.get("transcription_preview", "")
            return result
        else:
            st.error(f"API Error: {response.status_code} - {response.text}")
            return None
    except Exception as e:
        st.error(f"Connection error: {str(e)}")
        return None

def download_text_file(filename):
    """Download text file from API"""
    try:
        response = requests.get(f"{API_BASE_URL}/download-text-file/{filename}")
        if response.status_code == 200:
            return response.content
        else:
            st.error(f"Download Error: {response.status_code}")
            return None
    except Exception as e:
        st.error(f"Download connection error: {str(e)}")
        return None

def main():
    st.set_page_config(
        page_title="Meeting Analyzer",
        page_icon="🎙️",
        layout="wide"
    )
    
    init_session_state()
    
    st.title("🎙️ AI Meeting Analyzer")
    st.markdown("Upload a meeting recording to get automated transcription, meeting minutes, and action points. Results are automatically saved to text files.")
    
    # File upload section
    st.header("1. Upload Meeting Recording")
    uploaded_file = st.file_uploader(
        "Choose an audio file",
        type=["mp3", "wav", "m4a", "ogg"],
        help="Supported formats: MP3, WAV, M4A, OGG"
    )
    
    if uploaded_file:
        st.session_state.uploaded_file = uploaded_file
        st.audio(uploaded_file, format=uploaded_file.type)
        
        # Analyze button
        if st.button("Analyze Meeting", type="primary", use_container_width=True):
            with st.spinner("Analyzing meeting and saving to text file... This may take a few moments."):
                result = analyze_audio(uploaded_file)
                st.session_state.analysis_result = result
                if result:
                    st.success("Analysis completed and saved to text file!")
    
    # Display results
    if st.session_state.analysis_result:
        result = st.session_state.analysis_result
        
        st.header("📋 Meeting Analysis Results")
        
        # Create tabs for different sections
        tab1, tab2, tab3, tab4 = st.tabs(["Meeting Minutes", "Action Points", "Transcription", "Download"])
        
        with tab1:
            st.subheader("Meeting Minutes")
            mom = result["meeting_minutes"]
            
            col1, col2 = st.columns(2)
            
            with col1:
                st.markdown("#### 📝 Summary")
                st.write(mom["summary"])
                
                st.markdown("#### 👥 Participants")
                for participant in mom["participants"]:
                    st.write(f"• {participant}")
                        
        
        with tab2:
            st.subheader("Action Points")
            action_points = result["action_points"]
            
            if action_points:
                for i, action in enumerate(action_points, 1):
                    with st.expander(f"Action {i}: {action['task']}"):
                        col1, col2, col3 = st.columns(3)
                        with col1:
                            st.metric("Assignee", action["assignee"])
                        with col2:
                            st.metric("Deadline", action["deadline"])
                        with col3:
                            st.metric("Priority", action["priority"])
            else:
                st.info("No actionable items detected in this meeting.")
        
        with tab3:
            st.subheader("Meeting Transcription")
            
            if st.button("🔄 Load Full Transcription", key="load_full_transcription"):
                with st.spinner("Retrieving full transcription..."):
                    # You would need to implement this endpoint in your API
                    full_response = requests.get(f"{API_BASE_URL}/get-full-transcription")
                    if full_response.status_code == 200:
                        full_data = full_response.json()
                        st.session_state.full_transcription = full_data.get("full_transcription", "")
            
            # Check if we have full transcription in session state
            if "full_transcription" in st.session_state and st.session_state.full_transcription:
                st.text_area(
                    "Full Transcription",
                    value=st.session_state.full_transcription,
                    height=500,
                    key="full_transcription_session"
                )
            else:
                st.text_area(
                    "Transcription Preview", 
                    value=result["transcription_preview"],
                    height=300,
                    key="preview_only"
                )
                st.info("💡 The full transcription is available in the downloaded Word document.")
        
        with tab4:
            st.subheader("Download Options")
            
            # Text file download
            if result.get("text_filename"):
                st.markdown("#### 📄 Text File (Automatically Generated)")
                st.info(f"Text file has been automatically saved as: **{result['text_filename']}**")
                
                # Download button for the automatically generated text file
                file_content = download_text_file(result['text_filename'])
                if file_content:
                    st.download_button(
                        label="📥 Download Text File",
                        data=file_content,
                        file_name=result['text_filename'],
                        mime="text/plain",
                        use_container_width=True
                    )
            
            # JSON Export
            st.markdown("#### 📊 JSON Export")
            st.download_button(
                label="Download as JSON",
                data=json.dumps(result, indent=2, default=str),
                file_name=f"meeting_analysis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                mime="application/json",
                use_container_width=True
            )
            
            # List all available text files
            st.markdown("#### 📂 All Generated Text Files")
            try:
                files_response = requests.get(f"{API_BASE_URL}/list-text-files")
                if files_response.status_code == 200:
                    files_data = files_response.json()
                    if files_data.get("files"):
                        for file_info in files_data["files"][:5]:  # Show last 5 files
                            col1, col2, col3 = st.columns([3, 2, 1])
                            with col1:
                                st.text(file_info["filename"])
                            with col2:
                                st.text(f"Size: {file_info['size']} bytes")
                            with col3:
                                if st.button("Download", key=file_info["filename"]):
                                    file_content = download_text_file(file_info["filename"])
                                    if file_content:
                                        st.download_button(
                                            label="Download",
                                            data=file_content,
                                            file_name=file_info["filename"],
                                            mime="text/plain",
                                            key=f"dl_{file_info['filename']}"
                                        )
                    else:
                        st.info("No text files found.")
                else:
                    st.error("Could not retrieve file list")
            except Exception as e:
                st.error(f"Error loading file list: {str(e)}")

if __name__ == "__main__":
    main()