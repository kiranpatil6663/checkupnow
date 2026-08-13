
# CheckUpNow — AI-Powered Healthcare Appointment Platform

CheckUpNow is a full-stack medical appointment booking platform built on the MERN stack, extended with a Python/LangChain AI orchestration service. Patients can browse doctors, book/cancel/reschedule appointments, and pay online through a traditional UI — or do all of the above through a conversational AI assistant that understands natural language, reasons across multiple steps, and enforces safety guardrails around medical advice.

The AI layer demonstrates real LLM tool-calling: the model decides which action to take (search doctors, check availability, book, cancel, reschedule) and calls the appropriate backend function itself, rather than following a fixed script. It never touches the database directly — every action routes through the same Node.js REST API the frontend uses, keeping one single source of truth for business logic.


## Badges

![React](https://img.shields.io/badge/React-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)
![Node.js](https://img.shields.io/badge/Node.js-6DA55F?style=for-the-badge&logo=node.js&logoColor=white)
![Express](https://img.shields.io/badge/Express.js-000000?style=for-the-badge&logo=express&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB-4EA94B?style=for-the-badge&logo=mongodb&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-005571?style=for-the-badge&logo=fastapi)
![LangChain](https://img.shields.io/badge/LangChain-1C3C3C?style=for-the-badge&logo=langchain&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-38B2AC?style=for-the-badge&logo=tailwind-css&logoColor=white)
![JWT](https://img.shields.io/badge/JWT-black?style=for-the-badge&logo=JSON%20web%20tokens)


## Demo

Live app: https://checkupnow-frontend.onrender.com


## Tech Stack

Frontend: React, Vite, Tailwind CSS, React Router, Axios
Backend: Node.js, Express, MongoDB (Mongoose), JWT authentication, bcrypt
Payments: Razorpay (test mode, server-side signature verification)
AI Service: Python, FastAPI, LangChain, Groq (Llama 3.3 70B)
Deployment: Render (three independently deployed services)


## Features

Core Platform
- Role-based authentication (Patient / Doctor / Admin)
- Doctor browsing by specialty with real-time availability
- Appointment booking, cancellation, and rescheduling
- Razorpay payment integration with server-side signature verification
- Admin dashboard for managing doctors and appointments

AI Assistant
- Natural-language doctor search, slot checking, booking, cancellation, and rescheduling
- Multi-step agentic reasoning — e.g. "cancel my appointment with Dr. Smith" resolves the correct appointment and cancels it in a single turn, without the user needing to supply an ID manually
- Conversation memory across a chat session
- Deterministic safety guardrails: refuses medical advice/diagnosis requests, blocks prompt-injection attempts, and never exposes auth tokens to the LLM
- Automated evaluation suite with regression tests and latency metrics


## Architecture

Frontend (React) <---> Node/Express API (source of truth) <---> MongoDB Atlas
                              ^
                              | REST calls for tool execution
                              |
                    FastAPI AI Service (LangChain + Groq)
                    orchestration only, no direct DB access

The AI service never queries MongoDB directly. It calls the same Node REST API 
the frontend uses, so all business logic — validation, slot conflicts, 
authorization — lives in exactly one place.
## Installation

Prerequisites: Node.js 18+, Python 3.11, a MongoDB Atlas connection string, 
a free Groq API key (console.groq.com), and free Razorpay test API keys 
(dashboard.razorpay.com).

1. Backend

cd backend
npm install

Create backend/.env:
PORT=5000
MONGODB_URI=your_mongo_connection_string
JWT_SECRET=your_jwt_secret
ADMIN_EMAIL=your_admin_email
ADMIN_PASSWORD=your_admin_password
CLOUDINARY_NAME=your_cloudinary_name
CLOUDINARY_API_KEY=your_cloudinary_key
CLOUDINARY_SECRET_KEY=your_cloudinary_secret
RAZORPAY_KEY_ID=rzp_test_xxxxx
RAZORPAY_KEY_SECRET=your_test_secret
FRONTEND_URL=http://localhost:5173

npm run server


2. Frontend

cd frontend
npm install

Create frontend/.env:
VITE_BACKEND_URL=http://localhost:5000
VITE_AI_SERVICE_URL=http://localhost:8000
VITE_RAZORPAY_KEY_ID=rzp_test_xxxxx

npm run dev


3. AI Service

cd ai-service
py -3.11 -m venv venv
venv\Scripts\activate
pip install -r requirements.txt

Create ai-service/.env:
NODE_API_BASE_URL=http://localhost:5000
FRONTEND_URL=http://localhost:5173
ENVIRONMENT=development
GROQ_API_KEY=gsk_xxxxxxxxxxxx

uvicorn app.main:app --reload --port 8000

Visit http://localhost:8000/docs for interactive API documentation.
    
## Usage/Examples

Once all three services are running:

1. Visit http://localhost:5173 to use the standard booking flow (register, 
   browse doctors, book appointments, pay).

2. Click the chat bubble in the bottom-right corner to talk to the AI 
   assistant. Try prompts like:
   - "Do you have any dermatologists available?"
   - "What slots does Dr. Sarah Patel have next Tuesday?"
   - "Book me an appointment with a general physician tomorrow at 3pm"
   - "What appointments do I have?"
   - "Cancel my appointment with Dr. Emily Larson"

3. Run the automated evaluation suite:
   cd ai-service
   python -m tests.run_eval

   This runs a fixed set of test conversations against the live AI logic 
   and writes a timestamped results file to tests/results/.


## Roadmap

- AI conversation memory is supplied by the frontend per request, not 
  persisted server-side — it resets on page reload.
- reschedule_appointment is implemented as cancel-then-book rather than a 
  single atomic transaction.
- Slot booking has a theoretical race-condition window under concurrent 
  requests (no database-level locking).
- The LLM provider occasionally emits malformed tool-call syntax; the 
  service includes a recovery mechanism and bounded retry logic to handle this.


## License

This project is for educational and portfolio purposes.

