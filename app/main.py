# main.py - Unified Banking AI Application
# Adapted for your folder structure

import os
import json
import base64
import audioop
import asyncio
import traceback
from uuid import UUID
from datetime import datetime, date
from urllib.parse import parse_qs
from typing import Optional, Dict

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.websockets import WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware
from starlette.websockets import WebSocketState
from plivo import plivoxml
from motor.motor_asyncio import AsyncIOMotorClient

# Import from your structure
from config import create_azure_speech_recognizer, azure_text_to_speech
from core.db.sql import get_db_connection, SQL_QUERY_TEMPLATE, get_user_by_phone
from core.auth.auth import AuthService
from core.utils.utils import convert_datetime_to_str
from agents.orchestrator import Orchestrator
from routes import router as call_routes, ConnectCallModel, connect_call, disconnect_call

load_dotenv()

# Configuration
AZURE_OPENAI_API_ENDPOINT_P = os.getenv('AZURE_OPENAI_API_ENDPOINT_P')
AZURE_OPENAI_API_KEY_P = os.getenv('AZURE_OPENAI_API_KEY_P')
PORT = int(os.getenv("PORT", 8000))
HOST_URL = os.getenv('HOST_URL', 'wss://your-domain.com')
VOICE = 'alloy'

# MongoDB setup
mongo_client = AsyncIOMotorClient(os.getenv("MONGO_URI"))
db = mongo_client['devDB']
call_transcript_collection = db['CallTranscriptGT']

# FastAPI app
app = FastAPI(title="Unified Banking AI System", version="2.0.0")

# Mount static files
app.mount("/static", StaticFiles(directory="static"), name="static")

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include call management routes
app.include_router(call_routes, prefix="/api")

# Services
auth_service = AuthService()
orchestrator = Orchestrator()

# Active sessions
voice_sessions: Dict[str, dict] = {}
latest_call_ids: dict[int, set[int]] = {}
active_clients = {}
active_transcription_clients: Dict[int, dict] = {}

# ========================================
# STATIC PAGES
# ========================================

@app.get("/", response_class=HTMLResponse)
async def serve_home():
    """Serve login page"""
    with open("static/login.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

@app.get("/chat_page", response_class=HTMLResponse)
async def serve_chat():
    """Serve chat interface"""
    with open("static/chat.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

@app.get("/call_page", response_class=HTMLResponse)
async def serve_call():
    """Serve call transcription interface"""
    with open("static/connect_call.html", "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())

# ========================================
# AUTHENTICATION ENDPOINTS
# ========================================

@app.post("/login")
async def login(request: Request):
    """Login with phone number and MPIN"""
    try:
        data = await request.json()
        phone = data.get("phone", "").strip()
        mpin = data.get("mpin", "").strip()
        
        if not phone or not mpin:
            return JSONResponse({
                "success": False,
                "error": "Phone number and MPIN are required"
            }, status_code=400)
        
        # Authenticate
        result = auth_service.authenticate(phone, mpin)
        
        if not result["success"]:
            return JSONResponse(result, status_code=401)
        
        # Create session
        ip_address = request.client.host
        user_agent = request.headers.get('User-Agent')
        session_id = auth_service.create_session(
            result["phone"], 
            ip_address, 
            user_agent
        )
        
        if not session_id:
            return JSONResponse({
                "success": False,
                "error": "Failed to create session"
            }, status_code=500)
        
        # Get user accounts
        accounts = auth_service.get_user_accounts(result["phone"])
        
        # ✅ Calculate total balance
        total_balance = sum(acc.get('balance_current', 0) for acc in accounts)
        total_available = sum(acc.get('balance_available', 0) for acc in accounts)
        
        return JSONResponse({
            "success": True,
            "session_id": session_id,
            "phone": result["phone"],
            "name": result["name"],
            "user_id": result["user_id"],
            "accounts": accounts,
            "accounts_count": len(accounts),
            "total_balance": f"{total_balance:,.2f}",  # ✅ Format with commas
            "total_available": f"{total_available:,.2f}",  # ✅ Format with commas
            "message": result["message"]
        })
        
    except Exception as e:
        return JSONResponse({
            "success": False,
            "error": "login_failed",
            "exception": str(e),
            "trace": traceback.format_exc()
        }, status_code=500)

@app.post("/logout")
async def logout(request: Request):
    """Logout and destroy session"""
    try:
        data = await request.json()
        session_id = data.get("session_id")
        
        if session_id:
            auth_service.logout(session_id)
        
        return JSONResponse({"success": True, "message": "Logged out successfully"})
        
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=500)

@app.post("/verify_session")
async def verify_session(request: Request):
    """Verify if session is still valid"""
    try:
        data = await request.json()
        session_id = data.get("session_id")
        
        if not session_id:
            return JSONResponse({"valid": False, "error": "session_id required"}, status_code=400)
        
        result = auth_service.verify_session(session_id)
        
        if result["valid"]:
            return JSONResponse(result)
        else:
            return JSONResponse(result, status_code=401)
            
    except Exception as e:
        return JSONResponse({"valid": False, "error": str(e)}, status_code=500)

# ========================================
# CHAT ENDPOINTS
# ========================================

@app.post("/chat")
async def chat(request: Request):
    """Text-based chat with multi-agent system"""
    try:
        data = await request.json()
        session_id = data.get("session_id")
        message = data.get("message")
        
        if not session_id or not message:
            return JSONResponse({
                "success": False,
                "error": "session_id and message required"
            }, status_code=400)
        
        # Verify session
        session_data = auth_service.verify_session(session_id)
        
        if not session_data["valid"]:
            return JSONResponse({
                "success": False,
                "error": "Invalid or expired session",
                "session_expired": True
            }, status_code=401)
        
        phone = session_data["phone"]
        
        # Process with orchestrator
        result = orchestrator.process_query(phone, message, session_id)
        
        return JSONResponse(result)
        
    except Exception as e:
        return JSONResponse({
            "success": False,
            "error": "chat_failed",
            "exception": str(e),
            "trace": traceback.format_exc()
        }, status_code=500)

@app.post("/call")
async def call_endpoint(request: Request):
    """Voice call endpoint - used by voice interface"""
    try:
        data = await request.json()
        session_id = data.get("session_id")
        message = data.get("message")
        phone = data.get("caller_phone")

        if not session_id or not message:
            return JSONResponse({
                "success": False,
                "error": "session_id and message required"
            }, status_code=400)

        result = orchestrator.process_query(phone, message, session_id)
        return JSONResponse(result)

    except Exception as e:
        return JSONResponse({
            "success": False,
            "error": "chat_failed",
            "exception": str(e),
            "trace": traceback.format_exc()
        }, status_code=500)

# ========================================
# VOICE CALL ENDPOINTS
# ========================================

@app.api_route("/incoming-call", methods=["GET", "POST"])
async def handle_incoming_call(request: Request):
    """Handle incoming Plivo call and setup voice interface"""
    try:
        form_data = await request.form()
        caller_phone = form_data.get("From", "unknown")
        call_uuid = form_data.get("CallUUID", f"call_{datetime.now().timestamp()}")

        # Validate user
        user_details = get_user_by_phone(caller_phone)
        if not user_details:
            response = plivoxml.ResponseElement()
            response.add(plivoxml.SpeakElement(
                "Sorry, we couldn't find your registered number. "
                "Please register at our website first. Thank you for calling!",
                voice="Polly.Matthew",
                language="en-US"
            ))
            return HTMLResponse(
                '<?xml version="1.0" encoding="UTF-8"?>\n' + response.to_string(),
                media_type="application/xml"
            )

        user_id = user_details.get('user_id')

        # Call connect_call API
        connect_model = ConnectCallModel(ActionMode=11, UserID=user_id)
        connect_result = await connect_call(connect_model)

        if not connect_result or connect_result.get("status") != "success":
            response = plivoxml.ResponseElement()
            response.add(plivoxml.SpeakElement(
                "Sorry, we're experiencing technical difficulties. Please try again later.",
                voice="Polly.Matthew",
                language="en-US"
            ))
            return HTMLResponse(
                '<?xml version="1.0" encoding="UTF-8"?>\n' + response.to_string(),
                media_type="application/xml"
            )

        token_id = connect_result.get("token_id")
        call_id = connect_result.get("callId")

        # Store session indexed by USER_ID
        voice_sessions[str(user_id)] = {
            'user_id': user_id,
            'caller_phone': caller_phone,
            'call_uuid': call_uuid,
            'call_id': call_id,
            'token_id': token_id,
            'session_id': f"{user_id}_{call_id}",
            'call_start': datetime.now(),
            'conversation_history': []
        }
        
        print(f"✅ Session created for user_id: {user_id}")
        print(f"📊 Session data: {voice_sessions[str(user_id)]}")
        
        # Small delay to ensure session is committed
        await asyncio.sleep(0.1)

        # Create welcome response
        response = plivoxml.ResponseElement()
        user_name = user_details.get('full_name', '').split()[0] if user_details.get('full_name') else ''
        greeting = f"Hello{', ' + user_name if user_name else ''}! "
        greeting += "Welcome to your AI banking assistant. How can I help you today?"

        response.add(plivoxml.SpeakElement(
            greeting,
            voice="Polly.Matthew",
            language="en-US"
        ))

        # Connect to WebSocket media stream
        ws_url = f'{HOST_URL}/media-stream?user_id={user_id}'
        print(f"🔗 WebSocket URL: {ws_url}")
        
        response.add(plivoxml.StreamElement(
            ws_url,
            bidirectional=True,
            streamTimeout=86400,
            keepCallAlive=True,
            contentType="audio/x-mulaw;rate=8000",
            audioTrack="inbound"
        ))

        xml_response = '<?xml version="1.0" encoding="UTF-8"?>\n' + response.to_string()
        print(f"✅ Returning Plivo XML response")
        print(f"📋 XML Response:\n{xml_response}")
        print("="*60)
        
        return HTMLResponse(xml_response, media_type="application/xml")

    except Exception as e:
        print(f"❌ Error in incoming call: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Internal server error")

@app.websocket("/media-stream")
async def handle_media_stream(websocket: WebSocket):
    """Handle Plivo media stream for voice interaction"""
    print("="*60)
    print("🎤 WEBSOCKET CONNECTION ATTEMPT")
    print("="*60)
    
    await websocket.accept()
    print("✅ WebSocket accepted")

    # Get User ID from query params
    query_params = parse_qs(websocket.url.query)
    user_id_param = query_params.get("user_id", [None])[0]
    
    print(f"📋 Query params: {query_params}")
    print(f"👤 User ID from params: {user_id_param}")

    if not user_id_param:
        print("❌ No user_id in query params - closing connection")
        await websocket.close(code=1008, reason="Missing user_id parameter")
        return

    user_id_str = str(user_id_param)
    print(f"🔍 Looking for session: {user_id_str}")
    print(f"📊 Active sessions: {list(voice_sessions.keys())}")

    # ✅ FIX: Wait for session to be created (up to 10 seconds)
    session = None
    max_wait = 10  # seconds
    wait_interval = 0.5  # check every 500ms
    
    for i in range(int(max_wait / wait_interval)):
        if user_id_str in voice_sessions:
            session = voice_sessions[user_id_str]
            print(f"✅ Session found after {i * wait_interval:.1f}s")
            break
        
        if i == 0:
            print(f"⏳ Waiting for session to be created...")
        
        await asyncio.sleep(wait_interval)
    
    if not session:
        print(f"❌ Session not found for user_id: {user_id_str} after {max_wait}s wait")
        print(f"📊 Available sessions: {list(voice_sessions.keys())}")
        await websocket.close(code=1008, reason="Session not found")
        return

    print(f"✅ Session data: {session}")
    print(f"🎙️ Voice session started for user_id {user_id_str}")

    # Rest of your existing code...
    # Create Azure recognizer and stream
    try:
        print("🔧 Creating Azure Speech recognizer...")
        recognizer, stream = create_azure_speech_recognizer()
        print("✅ Azure Speech recognizer created")
    except Exception as e:
        print(f"❌ Failed to create Azure recognizer: {e}")
        import traceback
        traceback.print_exc()
        await websocket.close(code=1011, reason="Speech recognizer creation failed")
        return

    processing_response = False

    # Get the current running loop
    loop = asyncio.get_running_loop()

    # Recognizer Handlers
    def recognizing_handler(evt):
        partial = evt.result.text.strip()
        if partial:
            print(f"[Partial] {partial}")

    def recognized_handler(evt):
        nonlocal processing_response
        final_text = evt.result.text.strip()
        if not final_text:
            return

        print(f"✅ [Final] User said: {final_text}")

        if processing_response:
            print("⚠️  Already processing, skipping...")
            return

        processing_response = True

        # Add user message to history
        session["conversation_history"].append({
            "role": "user",
            "message": final_text,
            "timestamp": datetime.now().isoformat()
        })

        async def process_chat():
            try:
                phone_number = session["caller_phone"]
                processed_phone = phone_number[-10:] if len(phone_number) >= 10 else phone_number
                
                print(f"💾 Saving user transcript...")
                await save_conversation_transcript(session, "user", final_text)
                
                print(f"🤖 Processing with orchestrator...")
                # Use orchestrator
                chat_response = orchestrator.process_query(
                    processed_phone,
                    final_text,
                    session["session_id"]
                )

                assistant_message = chat_response.get(
                    "response",
                    "Sorry, I could not understand that."
                )

                print(f"✅ [Assistant] {assistant_message}")

                session["conversation_history"].append({
                    "role": "assistant",
                    "message": assistant_message,
                    "timestamp": datetime.now().isoformat()
                })

                print(f"💾 Saving assistant transcript...")
                await save_conversation_transcript(session, "assistant", assistant_message)

                print(f"🔊 Converting to speech...")
                audio_bytes = azure_text_to_speech(assistant_message)
                audio_b64 = base64.b64encode(audio_bytes).decode("utf-8")

                if websocket.client_state == WebSocketState.CONNECTED:
                    print(f"📤 Sending audio to Plivo ({len(audio_bytes)} bytes)")
                    await websocket.send_json({
                        "event": "playAudio",
                        "media": {
                            "contentType": "audio/x-mulaw",
                            "sampleRate": 8000,
                            "payload": audio_b64
                        }
                    })
                    print("✅ Audio sent successfully")
                else:
                    print(f"⚠️  WebSocket not connected, state: {websocket.client_state}")

            except Exception as e:
                print(f"❌ Error processing chat: {e}")
                import traceback
                traceback.print_exc()
            finally:
                nonlocal processing_response
                processing_response = False
                print("✅ Processing complete")

        asyncio.run_coroutine_threadsafe(process_chat(), loop)

    def session_stopped_handler(evt):
        print(f"⚠️  Speech recognition session stopped: {evt}")

    def canceled_handler(evt):
        print(f"⚠️  Speech recognition canceled: {evt}")

    # Connect handlers
    recognizer.recognizing.connect(recognizing_handler)
    recognizer.recognized.connect(recognized_handler)
    recognizer.session_stopped.connect(session_stopped_handler)
    recognizer.canceled.connect(canceled_handler)

    # Start continuous recognition with retry
    max_retries = 3
    for attempt in range(max_retries):
        try:
            print(f"🎙️ Starting continuous recognition (attempt {attempt + 1}/{max_retries})...")
            recognizer.start_continuous_recognition()
            print("✅ Recognition started successfully")
            break
        except Exception as e:
            print(f"⚠️  Attempt {attempt + 1} failed: {e}")
            if attempt == max_retries - 1:
                print(f"❌ All {max_retries} attempts failed")
                import traceback
                traceback.print_exc()
                await websocket.close(code=1011, reason="Recognition start failed")
                return
            await asyncio.sleep(1)

    # Receive audio from Plivo
    try:
        print("🎧 Listening for Plivo audio stream...")
        message_count = 0
        last_activity = datetime.now()
        
        async for message in websocket.iter_text():
            message_count += 1
            last_activity = datetime.now()
            
            if message_count % 100 == 0:
                print(f"📊 Processed {message_count} audio packets | Last activity: {last_activity.strftime('%H:%M:%S')}")
            
            data = json.loads(message)

            if data.get("event") == "media":
                if processing_response:
                    processing_response = False
                    print("🛑 User interrupted – stopping audio")
                    if websocket.client_state == WebSocketState.CONNECTED:
                        await websocket.send_json({"event": "stopAudio"})

                # Convert audio from mu-law 8kHz to PCM 16kHz
                audio = base64.b64decode(data["media"]["payload"])
                audio = audioop.ulaw2lin(audio, 2)
                audio = audioop.ratecv(audio, 2, 1, 8000, 16000, None)[0]
                stream.write(audio)

            elif data.get("event") == "start":
                print(f"✅ Plivo stream started: {data['start'].get('streamId', 'unknown')}")

            elif data.get("event") == "stop":
                print("🛑 Plivo call ended")
                break

    except WebSocketDisconnect:
        print("🔌 Plivo WebSocket disconnected")
    except Exception as e:
        print(f"❌ Error in media stream: {e}")
        traceback.print_exc()
    finally:
        print("🧹 Cleaning up...")
        try:
            recognizer.stop_continuous_recognition()
            print("✅ Recognition stopped")
        except:
            pass
        
        try:
            stream.close()
            print("✅ Stream closed")
        except:
            pass

        print(f"📞 Closing session for user_id {user_id_str}")

        # Call disconnect API
        user_id = session.get('user_id')
        token_id = session.get('token_id')

        if user_id and token_id:
            print(f"📞 Disconnecting call - User: {user_id}, Token: {token_id}")
            disconnect_model = ConnectCallModel(
                ActionMode=23,
                UserID=user_id,
                TokenID=token_id
            )
            try:
                await disconnect_call(disconnect_model)
                print("✅ Call disconnected successfully")
            except Exception as e:
                print(f"⚠️  Error disconnecting call: {e}")

        if user_id_str in voice_sessions:
            del voice_sessions[user_id_str]
            print(f"✅ Session deleted for user_id {user_id_str}")
        
        print("="*60)
        print("🏁 WEBSOCKET CONNECTION ENDED")
        print("="*60)
# ========================================
# TRANSCRIPTION FUNCTIONS
# ========================================

async def save_conversation_transcript(call_details: dict, role: str, message: str):
    """Save conversation transcript in MongoDB"""
    try:
        current_time = datetime.utcnow()
        user_id = int(call_details['user_id'])
        token_id = int(call_details.get('token_id', call_details.get('call_id')))
        call_id = int(call_details.get('call_id')) if call_details.get('call_id') else None

        existing_conversation = await call_transcript_collection.find_one({
            "user_id": user_id,
            "token_id": token_id
        })

        if existing_conversation:
            message_count = 0
            for key in existing_conversation.keys():
                if key.startswith('message'):
                    if key == 'message':
                        message_count = 1
                    elif '_' in key:
                        try:
                            num = int(key.split('_')[1])
                            message_count = max(message_count, num + 1)
                        except:
                            pass

            if message_count == 0:
                message_field = "message"
                role_field = "role"
            else:
                message_field = f"message_{message_count}"
                role_field = f"role_{message_count}"

            await call_transcript_collection.update_one(
                {"_id": existing_conversation["_id"]},
                {"$set": {message_field: message, role_field: role, "updated_at": current_time}}
            )
        else:
            conversation_doc = {
                "user_id": user_id,
                "token_id": token_id,
                "call_id": call_id,
                "caller_id": call_details['caller_phone'],
                "role": role,
                "message": message,
                "created_at": current_time
            }
            await call_transcript_collection.insert_one(conversation_doc)

    except Exception as e:
        print(f"Error saving conversation transcript: {e}")
        traceback.print_exc()

def parse_conversation(doc):
    """Convert MongoDB document to array of messages"""
    results = []
    created_time = doc.get("created_at")
    timestamp = (
        created_time.isoformat() if isinstance(created_time, datetime) else str(created_time)
    )

    if doc.get("message") and doc.get("role"):
        results.append({
            "message": doc["message"],
            "role": doc["role"],
            "timestamp": timestamp
        })

    for i in range(0, 100):
        msg_key = f"message_{i}"
        role_key = f"role_{i}"
        if msg_key in doc and role_key in doc:
            results.append({
                "message": doc[msg_key],
                "role": doc[role_key],
                "timestamp": timestamp
            })

    return results

# ========================================
# WEBSOCKET ENDPOINTS
# ========================================

async def watch_changes():
    """MongoDB Change Stream Listener"""
    try:
        async with call_transcript_collection.watch(full_document="updateLookup") as stream:
            async for change in stream:
                doc = change.get("fullDocument")
                if not doc:
                    continue

                for sid, client_data in active_clients.items():
                    ws = client_data["socket"]
                    filters = client_data.get("filter")

                    if not filters:
                        continue

                    if (
                        doc.get("user_id") == filters.get("user_id") and
                        doc.get("token_id") == filters.get("token_id") and
                        doc.get("call_id") == filters.get("call_id")
                    ):
                        payload = {
                            "type": change["operationType"],
                            "messages": parse_conversation(doc)
                        }
                        try:
                            if ws.client_state == WebSocketState.CONNECTED:
                                await ws.send_json(payload)
                        except Exception as e:
                            print(f"Error sending to websocket {sid}: {e}")
    except Exception as e:
        print(f"Error in watch_changes: {e}")
        await asyncio.sleep(5)
        asyncio.create_task(watch_changes())

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    sid = str(id(websocket))
    active_clients[sid] = {"socket": websocket, "filter": None}

    print(f"📱 Transcription WebSocket connected: {sid}")

    try:
        while True:
            data = await websocket.receive_json()
            print(f"📥 Received filter data: {data}")

            filter_data = {
                "user_id": int(data.get("user_id")),
                "token_id": int(data.get("token_id")),
                "call_id": int(data.get("call_id"))
            }

            active_clients[sid]["filter"] = filter_data
            print(f"🔍 Looking for transcript with filter: {filter_data}")

            existing = await call_transcript_collection.find_one(filter_data)

            await websocket.send_json({
                "type": "initial",
                "messages": parse_conversation(existing) if existing else []
            })

    except Exception as e:
        print(f"⚠️ Transcription WebSocket error: {e}")
    finally:
        active_clients.pop(sid, None)
        print(f"🔌 Transcription WebSocket disconnected: {sid}")


async def fetch_call_logs(user_id: int) -> list:
    """Fetch call logs for a user"""
    try:
        conn = get_db_connection()  # Use pyodbc instead of get_db_connection
        cursor = conn.cursor()
        
        # Updated query to match your actual tables
        query = """
            SELECT TOP 10
            CCIssueToken.TokenID,
            CCIssueToken.TokenNumber,
            CCIssueToken.user_id,
            CCIssueToken.Status AS TokenStatus,
            CCCallLog.CallID,
            CCCallLog.CallUniqueID,
            CCCallLog.InteractionDate,
            CCCallLog.CallStartTime,
            CCCallLog.CallEndTime,
            CCCallLog.CallDuration,
            CCCallLog.CallStatus,
            CCCallLog.Notes,
            user_identity.phone,
            user_identity.full_name,
            user_identity.email,
            user_identity.date_of_birth,
            user_identity.address_street,
            user_identity.address_city,
            user_identity.address_state,
            user_identity.address_zip,
            user_identity.address_country
        FROM CCCallLog
        INNER JOIN CCIssueToken 
            ON CCCallLog.TokenID = CCIssueToken.TokenID
        INNER JOIN user_identity 
            ON CCIssueToken.user_id = user_identity.user_id
        WHERE CCIssueToken.user_id = %s
        AND CCIssueToken.Status IN ('Open','InProgress','Closed')
        ORDER BY CCCallLog.CallStartTime DESC;
        """
        
        cursor.execute(query, (user_id,))
        
        # Convert to dict
        from core.db.sql import rows_to_dict
        results = rows_to_dict(cursor)
        
        cursor.close()
        conn.close()
        
        print(f"📊 Fetched {len(results)} call logs for user_id {user_id}")
        return results
        
    except Exception as e:
        print(f"❌ Error fetching call logs: {e}")
        import traceback
        traceback.print_exc()
        return []

async def call_log_watcher(user_id: int):
    """Watch for call log changes"""
    while user_id in active_transcription_clients:
        try:
            new_data = await fetch_call_logs(user_id)
            if new_data:
                current_ids = {row['CallID'] for row in new_data}
                if user_id not in latest_call_ids or latest_call_ids[user_id] != current_ids:
                    latest_call_ids[user_id] = current_ids
                    for websocket in active_transcription_clients[user_id]:
                        try:
                            if websocket.client_state == WebSocketState.CONNECTED:
                                await websocket.send_text(json.dumps({
                                    "type": "update",
                                    "data": convert_datetime_to_str(new_data)
                                }))
                        except:
                            pass
        except:
            pass
        await asyncio.sleep(5)

@app.websocket("/ws/transcription/{user_id}")
async def websocket_endpoint_transcription(websocket: WebSocket, user_id: int):
    """WebSocket for call log updates"""
    await websocket.accept()
    print(f"📱 Call logs WebSocket connected for user_id: {user_id}")
    
    if user_id not in active_transcription_clients:
        active_transcription_clients[user_id] = []
        asyncio.create_task(call_log_watcher(user_id))
    
    active_transcription_clients[user_id].append(websocket)
    
    try:
        # Send initial data
        print(f"📊 Fetching initial call logs for user_id: {user_id}")
        initial_data = await fetch_call_logs(user_id)
        
        if initial_data:
            print(f"✅ Sending {len(initial_data)} initial call logs")
            await websocket.send_text(json.dumps({
                "type": "init", 
                "data": convert_datetime_to_str(initial_data)
            }))
        else:
            print(f"⚠️ No call logs found for user_id: {user_id}")
            await websocket.send_text(json.dumps({
                "type": "init", 
                "data": []
            }))
        
        # Keep connection alive
        while True:
            await websocket.receive_text()
            
    except WebSocketDisconnect:
        print(f"🔌 Call logs WebSocket disconnected for user_id: {user_id}")
        active_transcription_clients[user_id].remove(websocket)
        if not active_transcription_clients[user_id]:
            del active_transcription_clients[user_id]

# ========================================
# UTILITY ENDPOINTS
# ========================================

@app.get("/health")
async def health():
    """Health check"""
    return {"status": "ok", "version": "2.0.0"}

# ========================================
# STARTUP
# ========================================

@app.on_event("startup")
async def startup_event():
    """Initialize on startup"""
    asyncio.create_task(watch_changes())
    print("✅ Unified Banking AI System started")
    print(f"📞 Voice: {HOST_URL}")
    print(f"💬 Chat: http://localhost:{PORT}/chat_page")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT)