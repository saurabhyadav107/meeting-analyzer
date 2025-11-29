# AI Meeting Analyzer

A production-ready system for automated meeting transcription and analysis using Google Gemini AI.

## Features

- 🎙️ Audio file transcription
- 📋 Automated meeting minutes generation
- ✅ Action points extraction
- 🚀 FastAPI backend with async processing
- 💻 Streamlit frontend
- 📊 JSON and text export

## Setup

1. **Install dependencies:**
```bash
pip install -r requirements.txt

**2.Set up environment:**

cp .env.example .env
# Add your Google Gemini API key to .env

python run_api.py

python run_streamlit.py