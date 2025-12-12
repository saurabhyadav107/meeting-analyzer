import streamlit as st
import requests
import os
import json
from datetime import datetime
import time

# Configuration
API_BASE_URL = os.getenv("API_URL", "http://localhost:8000")

def init_session_state():
    if "analysis_result" not in st.session_state:
        st.session_state.analysis_result = None
    if "uploaded_file" not in st.session_state:
        st.session_state.uploaded_file = None
    if "full_transcription" not in st.session_state:
        st.session_state.full_transcription = ""

def analyze_audio(file, Title, dateandtime, venue):
    try:
        files = {
            "file": (file.name, file.getvalue(), file.type)
        }

        data = {
            "Title": Title,
            "dateandtime": dateandtime,
            "venue": venue
        }

        response = requests.post(
            f"{API_BASE_URL}/analyze-meeting",
            files=files,
            data=data
        )
        
        if response.status_code == 200:
            result = response.json()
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
        page_title="AI Meeting Analyzer",
        page_icon="🎙️",
        layout="wide"
    )

    init_session_state()

    # Header
    st.markdown(
        """
        <h1 style="margin-bottom:0">🎙️ AI Meeting Analyzer</h1>
        <p style="font-size:16px; color:#555;">
        Upload an audio file to automatically generate meeting minutes, action items, and transcription.
        Results are saved and downloadable.
        </p>
        """,
        unsafe_allow_html=True
    )

    # Meeting details input
    with st.container():
        st.markdown("### Meeting Details")
        colA, colB, colC = st.columns(3)
        with colA:
            Title = st.text_input("Meeting Title")
        with colB:
            dateandtime = st.text_input("Date & Time")
        with colC:
            venue = st.text_input("Venue")

    st.markdown("---")

    # File upload
    st.markdown("### Upload Recording")
    uploaded_file = st.file_uploader(
        "Audio file",
        type=["mp3", "wav", "m4a", "ogg", "mp4"],
        help="Supported formats: mp3, wav, m4a, ogg, mp4"
    )

    if uploaded_file:
        st.session_state.uploaded_file = uploaded_file
        st.audio(uploaded_file, format=uploaded_file.type)

        if st.button("Start Analysis", type="primary", use_container_width=True):
            if not Title:
                st.error("Please provide a meeting Title.")
            else:
                with st.spinner("Analyzing meeting and saving to text file..."):
                    result = analyze_audio(uploaded_file, Title, dateandtime, venue)

                st.session_state.analysis_result = result
                st.success("Analysis completed!")


    # Display results
    if st.session_state.analysis_result:
        result = st.session_state.analysis_result

        st.markdown("## Results")
        tab1, tab2, tab3, tab4 = st.tabs([
            "Meeting Minutes",
            "Action Items",
            "Transcription",
            "Downloads"
        ])

        # ------------------------------
        # Meeting Minutes
        # ------------------------------
        with tab1:
            mom = result["meeting_minutes"]
            st.markdown("### Summary")
            
            
            st.markdown("#### Summary 1")
            st.write(mom.get("summary1", ""))
            st.markdown("#### Summary 2")
            st.write(mom.get("summary2", ""))
        
            st.markdown("#### Participants")
            for p in mom.get("participants", []):
                st.write(f"• {p}")
        # ------------------------------
        # Action Points
        # ------------------------------
        with tab2:
            st.markdown("### Action Points")
            actions = result.get("action_points", [])

            if actions:
                for i, act in enumerate(actions, 1):
                    with st.expander(f"🔹 {act['task']}"):
                        # Use columns for structured layout
                        col1, col2, col3 = st.columns([2, 2, 1])

                        # Assignee
                        with col1:
                            st.markdown(
                                f"<p style='font-weight:600; font-size:16px; margin-bottom:0'>Assignee</p>"
                                f"<p style='font-size:14px; color:#444'>{act.get('assignee','Not specified')}</p>",
                                unsafe_allow_html=True
                            )

                        # Deadline
                        with col2:
                            st.markdown(
                                f"<p style='font-weight:600; font-size:16px; margin-bottom:0'>Deadline</p>"
                                f"<p style='font-size:14px; color:#444'>{act.get('deadline','Not specified')}</p>",
                                unsafe_allow_html=True
                            )

                        # Priority
                        with col3:
                            priority = act.get('priority','Medium')
                            color = "#d9534f" if priority.lower()=='high' else "#f0ad4e" if priority.lower()=='medium' else "#5bc0de"
                            st.markdown(
                                f"<p style='font-weight:600; font-size:16px; margin-bottom:0'>Priority</p>"
                                f"<p style='font-size:14px; color:{color}; font-weight:600'>{priority}</p>",
                                unsafe_allow_html=True
                            )
            else:
                st.info("No action items detected.")


        # ------------------------------
        # Transcription
        # ------------------------------
        with tab3:
            st.markdown("### Full Transcription")
            # if st.button("Load Full Transcription"):
            #     with st.spinner("Fetching full transcription..."):
            #         full_resp = requests.get(f"{API_BASE_URL}/get-full-transcription")
            #         if full_resp.status_code == 200:
            #             st.session_state.full_transcription = full_resp.json().get("full_transcription", "")

            transcription = st.session_state.get("full_transcription") or result.get("transcription_preview", "")
            st.text_area(
                "Transcription",
                transcription,
                height=650
            )

        # ------------------------------
        # Downloads
        # ------------------------------
        with tab4:
            st.markdown("### Download Files")

            # Generated docs file
            text_filename = result.get("text_filename")
            if text_filename:
                st.info(f"Generated file: {text_filename}")
                file_data = download_text_file(text_filename)
                if file_data:
                    st.download_button(
                        label="📥 Download Docs File",
                        data=file_data,
                        file_name=text_filename,
                        mime="text/plain",
                        use_container_width=True
                    )

            # JSON Export
            st.markdown("### Export JSON")
            st.download_button(
                "Download JSON",
                data=json.dumps(result, indent=2, default=str),
                file_name=f"meeting_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                mime="application/json",
                use_container_width=True
            )

            # List previous files
            st.markdown("### Previous Files")
            try:
                resp = requests.get(f"{API_BASE_URL}/list-text-files")
                if resp.status_code == 200:
                    files = resp.json().get("files", [])
                    for f in files[:5]:
                        f1, f2, f3 = st.columns([4, 2, 2])
                        f1.write(f["filename"])
                        f2.write(f"{f['size']} bytes")
                        if f3.button("Download", key=f["filename"]):
                            fc = download_text_file(f["filename"])
                            if fc:
                                st.download_button(
                                    "Save",
                                    fc,
                                    file_name=f["filename"],
                                    key=f"save_{f['filename']}"
                                )
            except Exception as e:
                st.error(f"Error loading previous files: {str(e)}")

if __name__ == "__main__":
    main()
