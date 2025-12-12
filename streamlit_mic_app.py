# streamlit_mic_app.py

import streamlit as st
import asyncio
import websockets
import base64
import json
import time
import queue
import threading
from datetime import datetime
from typing import Optional, Dict, Any
import av
from streamlit_webrtc import webrtc_streamer, WebRtcMode, RTCConfiguration, AudioProcessorBase
import logging
import warnings

# Suppress warnings
warnings.filterwarnings("ignore")

# --- Configuration ---
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

FASTAPI_WS_URL = "ws://127.0.0.1:8000/api/v1"
SESSION_ID = "s101"

RTC_CONFIG = RTCConfiguration(
    {
        "iceServers": [
            {"urls": ["stun:stun.l.google.com:19302"]},
            {"urls": ["stun:stun1.l.google.com:19302"]},
        ]
    }
)

# --- Global Variables ---
audio_queue = queue.Queue(maxsize=200)
transcript_queue = queue.Queue()
audio_processor_instance = None

# --- Session State Initialization ---

def init_session_state():
    """Initialize all session state variables."""
    defaults = {
        'app_state': 'IDLE',  # IDLE, PERMISSION_GRANTED, RECORDING, ERROR
        'permission_status': 'not_requested',  # not_requested, denied, granted
        'mic_ready': False,
        'transcript': "",
        'chunks': [],
        'chunk_count': 0,
        'error_message': "",
        'connection_start_time': None,
        'last_message_time': None,
        'websocket_worker': None,
        'show_permission_guide': True,
        'webrtc_key': 0,
        'permission_requested': False,
        'audio_processing_active': False,
        'webrtc_playing': False,
        'bytes_sent': 0,
        'frames_processed': 0
    }
    
    for key, default_value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = default_value

init_session_state()

# --- Audio Processor Class ---

class AudioProcessor(AudioProcessorBase):
    """Handles audio processing from WebRTC."""
    
    def __init__(self):
        super().__init__()
        self.sample_rate = 16000
        self.channels = 1
        self.is_active = False
        self.frame_count = 0
        self.last_activity_time = time.time()
        global audio_processor_instance
        audio_processor_instance = self
        logger.info("🎤 AudioProcessor initialized")
        
    def activate(self):
        """Activate audio processing."""
        self.is_active = True
        logger.info("✅ AudioProcessor activated")
        
    def deactivate(self):
        """Deactivate audio processing."""
        self.is_active = False
        logger.info("⏸️ AudioProcessor deactivated")
        
    def recv_queued(self, frames):
        """Process audio frames in real-time."""
        if not self.is_active:
            return frames
            
        try:
            for frame in frames:
                if frame is None:
                    continue
                    
                # Convert audio frame to bytes
                audio_array = frame.to_ndarray()
                
                # Check if audio contains actual data (not silence)
                if audio_array.any():
                    audio_bytes = audio_array.tobytes()
                    
                    # Simple energy check (not silence)
                    if abs(audio_array.mean()) > 0.001:
                        audio_b64 = base64.b64encode(audio_bytes).decode('utf-8')
                        
                        # Put in queue for WebSocket sending
                        try:
                            audio_queue.put_nowait({
                                "timestamp": time.time(),
                                "data": audio_b64,
                                "sample_rate": self.sample_rate,
                                "channels": self.channels,
                                "frame_size": len(audio_bytes)
                            })
                            
                            self.frame_count += 1
                            st.session_state.frames_processed = self.frame_count
                            st.session_state.bytes_sent += len(audio_b64)
                            self.last_activity_time = time.time()
                            
                            logger.debug(f"Audio frame processed: {self.frame_count}")
                            
                        except queue.Full:
                            logger.warning("Audio queue full, dropping frame")
                
        except Exception as e:
            logger.error(f"Audio processing error: {e}")
            
        return frames

# --- WebSocket Manager ---

class WebSocketManager:
    """Manages WebSocket connection and message handling."""
    
    def __init__(self):
        self.ws = None
        self.running = False
        self.connected = False
        
    async def connect(self, session_id: str):
        """Establish WebSocket connection."""
        ws_url = f"{FASTAPI_WS_URL}/ws/transcribe/{session_id}"
        
        try:
            logger.info(f"Connecting to WebSocket: {ws_url}")
            self.ws = await asyncio.wait_for(
                websockets.connect(
                    ws_url, 
                    ping_interval=10,
                    ping_timeout=20,
                    close_timeout=10
                ),
                timeout=10.0
            )
            
            self.connected = True
            logger.info("✅ WebSocket connected successfully")
            return True
            
        except Exception as e:
            logger.error(f"Connection failed: {e}")
            st.session_state.error_message = f"Connection error: {str(e)}"
            return False
    
    async def send_audio_chunk(self, chunk_data: dict):
        """Send audio chunk to server."""
        if not self.connected or not self.ws or not self.ws.open:
            logger.warning("WebSocket not connected, cannot send audio")
            return False
            
        try:
            # Send the base64 audio data
            await self.ws.send(chunk_data["data"])
            
            # Update counters
            st.session_state.chunk_count += 1
            
            # Log every 10 chunks
            if st.session_state.chunk_count % 10 == 0:
                logger.info(f"Sent {st.session_state.chunk_count} audio chunks")
                
            return True
            
        except Exception as e:
            logger.error(f"Failed to send audio chunk: {e}")
            self.connected = False
            return False
    
    async def receive_messages(self):
        """Receive transcription messages."""
        logger.info("Starting to receive messages...")
        
        while self.running and self.connected and self.ws and self.ws.open:
            try:
                # Wait for message with timeout
                message = await asyncio.wait_for(self.ws.recv(), timeout=15)
                
                # Update last message time
                st.session_state.last_message_time = time.time()
                
                try:
                    # Try to parse as JSON
                    data = json.loads(message)
                    
                    if data.get("type") == "transcription_chunk":
                        text = data.get("data", {}).get("text", "")
                        if text:
                            st.session_state.transcript += text + " "
                            logger.debug(f"Received transcript: {text[:50]}...")
                            
                    elif data.get("type") == "connection_established":
                        logger.info("Server connection established")
                        
                except json.JSONDecodeError:
                    # If not JSON, treat as plain text
                    if message and message not in ["PONG", "ping"]:
                        st.session_state.transcript += message + " "
                        logger.debug(f"Received plain text: {message[:50]}...")
                        
            except asyncio.TimeoutError:
                # Send ping to keep connection alive
                try:
                    await self.ws.send("PING")
                except:
                    pass
                continue
            except websockets.exceptions.ConnectionClosed:
                logger.info("WebSocket connection closed")
                break
            except Exception as e:
                logger.error(f"Error receiving message: {e}")
                break
    
    async def stop(self):
        """Stop the WebSocket connection."""
        logger.info("Stopping WebSocket connection...")
        self.running = False
        
        if self.ws and self.ws.open:
            try:
                await self.ws.send("STOP_RECORDING")
                await asyncio.sleep(0.5)
                await self.ws.close()
                logger.info("WebSocket closed properly")
            except Exception as e:
                logger.error(f"Error closing WebSocket: {e}")
        
        self.connected = False

# --- Worker Thread ---

def websocket_worker(session_id: str):
    """Background worker for WebSocket operations."""
    async def main():
        manager = WebSocketManager()
        
        # Connect to server
        if not await manager.connect(session_id):
            st.session_state.app_state = 'ERROR'
            return
        
        manager.running = True
        
        # Start receiving messages in background
        receive_task = asyncio.create_task(manager.receive_messages())
        
        logger.info("🎤 Starting audio processing loop...")
        audio_sent_count = 0
        
        # Main processing loop - send audio chunks
        while (manager.running and 
               st.session_state.app_state == 'RECORDING' and
               st.session_state.audio_processing_active):
            
            try:
                # Get audio chunk from queue (non-blocking)
                if not audio_queue.empty():
                    chunk_data = audio_queue.get_nowait()
                    
                    # Send to server
                    success = await manager.send_audio_chunk(chunk_data)
                    
                    if success:
                        audio_sent_count += 1
                        
                        # Log progress
                        if audio_sent_count % 20 == 0:
                            logger.info(f"Audio chunks sent: {audio_sent_count}")
                            logger.info(f"Queue size: {audio_queue.qsize()}")
                    
                    # Small delay to prevent overwhelming the server
                    await asyncio.sleep(0.01)
                    
                else:
                    # Queue empty, small sleep
                    await asyncio.sleep(0.05)
                    
            except queue.Empty:
                # Queue is empty, sleep a bit
                await asyncio.sleep(0.1)
            except Exception as e:
                logger.error(f"Error in audio sending loop: {e}")
                break
        
        # Cleanup
        logger.info("Cleaning up WebSocket worker...")
        manager.running = False
        receive_task.cancel()
        
        try:
            await receive_task
        except:
            pass
        
        await manager.stop()
        logger.info("WebSocket worker stopped")
    
    # Run in event loop
    asyncio.set_event_loop(asyncio.new_event_loop())
    loop = asyncio.get_event_loop()
    loop.run_until_complete(main())

# --- UI Components ---

def display_status_indicator():
    """Display current status indicator."""
    status_config = {
        'IDLE': ('🟢 Ready to start', '#4CAF50'),
        'PERMISSION_GRANTED': ('✅ Permission granted! Click "START TRANSCRIPTION"', '#4CAF50'),
        'REQUESTING_PERMISSION': ('🟡 Requesting microphone access...', '#FF9800'),
        'RECORDING': ('🔴 Recording in progress - Speak now!', '#F44336'),
        'ERROR': ('🔴 Error occurred', '#F44336')
    }
    
    current_status = st.session_state.app_state
    message, color = status_config.get(current_status, ('Unknown', '#9E9E9E'))
    
    st.markdown(f"""
    <div style="padding: 15px; border-radius: 8px; background-color: {color}20; 
                border-left: 5px solid {color}; margin: 15px 0; font-size: 16px;">
        <strong>{message}</strong>
    </div>
    """, unsafe_allow_html=True)
    
    # Show recording stats if recording
    if st.session_state.app_state == 'RECORDING':
        cols = st.columns(4)
        with cols[0]:
            st.metric("Chunks Sent", st.session_state.chunk_count)
        with cols[1]:
            st.metric("Queue Size", audio_queue.qsize())
        with cols[2]:
            st.metric("Frames", st.session_state.frames_processed)
        with cols[3]:
            if st.session_state.connection_start_time:
                duration = time.time() - st.session_state.connection_start_time
                st.metric("Duration", f"{duration:.1f}s")

def display_control_buttons():
    """Display control buttons based on current state."""
    col1, col2, col3 = st.columns([2, 2, 1])
    
    with col1:
        if st.session_state.app_state == 'IDLE':
            if st.button("🎤 REQUEST MICROPHONE ACCESS", 
                        type="primary",
                        use_container_width=True,
                        key="request_permission"):
                st.session_state.app_state = 'REQUESTING_PERMISSION'
                st.session_state.permission_requested = True
                st.session_state.webrtc_key += 1
                st.rerun()
        
        elif st.session_state.app_state == 'PERMISSION_GRANTED':
            if st.button("▶️ START TRANSCRIPTION", 
                        type="primary",
                        use_container_width=True,
                        key="start_transcription"):
                start_transcription()
        
        elif st.session_state.app_state == 'REQUESTING_PERMISSION':
            st.button("⏳ Requesting Permission...", 
                     disabled=True,
                     use_container_width=True)
    
    with col2:
        if st.session_state.app_state == 'RECORDING':
            if st.button("⏹️ STOP TRANSCRIPTION", 
                        type="secondary",
                        use_container_width=True,
                        key="stop_transcription"):
                stop_transcription()
    
    with col3:
        if st.button("🔄 Reset", 
                    use_container_width=True,
                    help="Reset application"):
            reset_application()

def display_microphone_component():
    """Display the WebRTC microphone component."""
    st.markdown("---")
    st.subheader("🎤 Microphone Status")
    
    # Show different states
    if st.session_state.app_state == 'REQUESTING_PERMISSION':
        st.info("""
        ### ⚠️ Permission Requested
        
        1. Browser should show a permission popup
        2. Click **"Allow"** or **"Permit"**
        3. Microphone will activate automatically
        
        *If no popup appears, check browser settings or refresh page.*
        """)
        
        # Permission check component
        webrtc_ctx = webrtc_streamer(
            key=f"permission_check_{st.session_state.webrtc_key}",
            mode=WebRtcMode.SENDONLY,
            media_stream_constraints={
                "video": False,
                "audio": {
                    "sampleRate": 16000,
                    "channelCount": 1,
                    "echoCancellation": True,
                }
            },
            rtc_configuration=RTC_CONFIG,
            desired_playing_state=True,
        )
        
        # Check if permission granted
        if webrtc_ctx.state.playing:
            st.session_state.permission_status = 'granted'
            st.session_state.app_state = 'PERMISSION_GRANTED'
            st.session_state.webrtc_playing = True
            st.success("✅ Microphone permission granted!")
            st.rerun()
    
    elif st.session_state.app_state == 'PERMISSION_GRANTED':
        st.success("✅ Microphone is ready!")
        st.info("Click **'START TRANSCRIPTION'** to begin recording.")
        
        # Show preview component
        webrtc_streamer(
            key="mic_preview",
            mode=WebRtcMode.SENDONLY,
            media_stream_constraints={"video": False, "audio": True},
            rtc_configuration=RTC_CONFIG,
            desired_playing_state=False,
        )
    
    elif st.session_state.app_state == 'RECORDING':
        # CRITICAL: Create new AudioProcessor for recording
        audio_processor = AudioProcessor()
        
        # Activate audio processing
        audio_processor.activate()
        st.session_state.audio_processing_active = True
        
        st.success("🔴 **Recording Active** - Speak into your microphone")
        
        # Recording component with audio processor
        webrtc_ctx = webrtc_streamer(
            key="active_recording",
            mode=WebRtcMode.SENDONLY,
            media_stream_constraints={
                "video": False,
                "audio": {
                    "sampleRate": 16000,
                    "channelCount": 1,
                    "echoCancellation": True,
                    "noiseSuppression": True,
                    "autoGainControl": True,
                },
            },
            audio_processor_factory=lambda: audio_processor,
            rtc_configuration=RTC_CONFIG,
            desired_playing_state=True,
        )
        
        # Monitor WebRTC state
        if webrtc_ctx.state.playing:
            st.session_state.webrtc_playing = True
        else:
            st.warning("⚠️ Microphone not active. Check connection.")
    
    else:
        st.info("Click 'REQUEST MICROPHONE ACCESS' to begin.")

def display_transcript():
    """Display the live transcript."""
    st.markdown("---")
    st.subheader("📝 Live Transcription")
    
    # Create expandable transcript area
    with st.expander("View Transcription", expanded=True):
        if st.session_state.transcript:
            # Auto-growing text area
            height = min(400, max(200, len(st.session_state.transcript) // 4))
            st.text_area(
                "Transcription Output",
                value=st.session_state.transcript,
                height=height,
                key="transcript_display",
                label_visibility="collapsed"
            )
        else:
            # Show guidance based on state
            if st.session_state.app_state == 'RECORDING':
                st.info("""
                🎤 **Speak now!** 
                
                Your speech will appear here in real-time.
                
                *If nothing appears after 10 seconds:*
                1. Check microphone is not muted
                2. Speak louder into the microphone
                3. Check console for errors (F12)
                """)
            else:
                st.info("Transcription will appear here once recording starts.")

# --- Core Functions ---

def start_transcription():
    """Start the transcription process."""
    logger.info("=== STARTING TRANSCRIPTION ===")
    
    # Reset counters
    st.session_state.chunk_count = 0
    st.session_state.frames_processed = 0
    st.session_state.bytes_sent = 0
    st.session_state.transcript = ""
    
    # Clear audio queue
    while not audio_queue.empty():
        try:
            audio_queue.get_nowait()
        except:
            pass
    
    # Update state
    st.session_state.app_state = 'RECORDING'
    st.session_state.connection_start_time = time.time()
    st.session_state.audio_processing_active = True
    
    logger.info(f"Audio queue cleared. Starting size: {audio_queue.qsize()}")
    
    # Start WebSocket worker
    st.session_state.websocket_worker = threading.Thread(
        target=websocket_worker,
        args=(SESSION_ID,),
        daemon=True
    )
    st.session_state.websocket_worker.start()
    
    logger.info("WebSocket worker started")
    
    st.toast("🎤 Transcription started! Speak into your microphone.", icon="🎤")
    
    # Force rerun to update UI
    st.rerun()

def stop_transcription():
    """Stop the transcription process."""
    logger.info("=== STOPPING TRANSCRIPTION ===")
    
    # Deactivate audio processing
    st.session_state.audio_processing_active = False
    
    # Update state
    st.session_state.app_state = 'PERMISSION_GRANTED'
    
    # Log final stats
    logger.info(f"Final stats - Chunks: {st.session_state.chunk_count}, "
                f"Queue: {audio_queue.qsize()}, "
                f"Transcript: {len(st.session_state.transcript)} chars")
    
    st.toast(f"⏹️ Transcription stopped. {st.session_state.chunk_count} chunks sent.", icon="✅")
    
    # Show summary
    if st.session_state.transcript:
        st.success(f"✅ Transcription complete! {len(st.session_state.transcript)} characters transcribed.")
    
    st.rerun()

def reset_application():
    """Reset the entire application."""
    logger.info("=== RESETTING APPLICATION ===")
    
    # Clear audio queue
    while not audio_queue.empty():
        try:
            audio_queue.get_nowait()
        except:
            pass
    
    # Clear transcript queue
    while not transcript_queue.empty():
        try:
            transcript_queue.get_nowait()
        except:
            pass
    
    # Reset session state
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    
    init_session_state()
    
    logger.info("Application reset complete")
    st.rerun()

# --- Main Application ---

def main():
    # Page configuration
    st.set_page_config(
        page_title="AI Transcription Studio",
        page_icon="🎙️",
        layout="wide"
    )
    
    # Custom CSS
    st.markdown("""
        <style>
        .stButton > button {
            height: 3em;
            font-size: 16px;
            border-radius: 8px;
        }
        .metric-card {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            padding: 15px;
            border-radius: 10px;
            color: white;
            margin: 5px;
        }
        </style>
    """, unsafe_allow_html=True)
    
    # Header
    st.title("🎙️ AI Transcription Studio")
    st.caption("Real-time speech-to-text with AI processing")
    
    # Status indicator
    display_status_indicator()
    
    # Control buttons
    display_control_buttons()
    
    # Microphone component
    display_microphone_component()
    
    # Transcript display
    display_transcript()
    
    # Sidebar with detailed info
    with st.sidebar:
        st.header("📊 Debug Panel")
        
        # Current state
        st.write(f"**App State:** `{st.session_state.app_state}`")
        st.write(f"**Permission:** `{st.session_state.permission_status}`")
        st.write(f"**Audio Processing:** `{st.session_state.audio_processing_active}`")
        st.write(f"**WebRTC Playing:** `{st.session_state.webrtc_playing}`")
        
        st.markdown("---")
        st.subheader("Statistics")
        
        # Real-time metrics
        col1, col2 = st.columns(2)
        with col1:
            st.metric("Audio Queue", audio_queue.qsize())
        with col2:
            st.metric("Chunks Sent", st.session_state.chunk_count)
        
        col3, col4 = st.columns(2)
        with col3:
            st.metric("Frames Processed", st.session_state.frames_processed)
        with col4:
            st.metric("Bytes Sent", st.session_state.bytes_sent)
        
        # Connection info
        if st.session_state.connection_start_time:
            duration = time.time() - st.session_state.connection_start_time
            st.metric("Recording Time", f"{duration:.1f}s")
        
        # Error display
        if st.session_state.error_message:
            st.markdown("---")
            st.error(f"**Error:** {st.session_state.error_message}")
        
        # Download button
        if st.session_state.transcript:
            st.markdown("---")
            st.download_button(
                label="📥 Download Transcript",
                data=st.session_state.transcript,
                file_name=f"transcript_{SESSION_ID}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
                mime="text/plain",
                use_container_width=True
            )
        
        # Test buttons
        with st.expander("Test Controls"):
            if st.button("Test Audio Queue"):
                # Add test audio to queue
                test_audio = base64.b64encode(b"test_audio_data").decode('utf-8')
                audio_queue.put({
                    "timestamp": time.time(),
                    "data": test_audio,
                    "sample_rate": 16000,
                    "channels": 1
                })
                st.success(f"Test audio added. Queue size: {audio_queue.qsize()}")
            
            if st.button("Force UI Update"):
                st.rerun()
    
    # Auto-refresh logic
    if st.session_state.app_state == 'RECORDING':
        # More frequent updates when recording
        time.sleep(0.3)
        st.rerun()
    elif st.session_state.app_state == 'REQUESTING_PERMISSION':
        # Check for permission periodically
        time.sleep(1)
        st.rerun()

if __name__ == "__main__":
    main()