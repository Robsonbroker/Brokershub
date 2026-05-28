from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

from fastapi import FastAPI, APIRouter, HTTPException, Request, Response, Depends
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field, ConfigDict, EmailStr
from typing import List, Optional, Dict, Any, Literal
from datetime import datetime, timezone, timedelta
from bson import ObjectId
import os
import logging
import bcrypt
import jwt
import secrets
from emergentintegrations.llm.chat import LlmChat, UserMessage
from services.whatsapp import send_message as send_whatsapp_message, is_twilio_configured
from scheduler import start_scheduler, stop_scheduler

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Create the main app
app = FastAPI()
api_router = APIRouter(prefix="/api")

# JWT Configuration
JWT_ALGORITHM = "HS256"
JWT_SECRET = os.environ['JWT_SECRET']

# ===== UTILITY FUNCTIONS =====

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password.encode('utf-8'), salt)
    return hashed.decode('utf-8')

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

def create_access_token(user_id: str, email: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=15),
        "type": "access"
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def create_refresh_token(user_id: str) -> str:
    payload = {
        "sub": user_id,
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
        "type": "refresh"
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

async def get_current_user(request: Request) -> dict:
    token = request.cookies.get("access_token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token type")
        user = await db.users.find_one({"_id": ObjectId(payload["sub"])})
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        user["_id"] = str(user["_id"])
        user.pop("password_hash", None)
        return user
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

# ===== PYDANTIC MODELS =====

class UserRegister(BaseModel):
    email: EmailStr
    password: str
    name: str
    role: Optional[str] = "corretor"

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    created_at: Optional[datetime] = None

class LeadCreate(BaseModel):
    name: str
    phone: str
    email: Optional[str] = None
    source: str
    enterprise: Optional[str] = None
    notes: Optional[str] = None

class LeadUpdate(BaseModel):
    status: Optional[str] = None
    assigned_to: Optional[str] = None
    notes: Optional[str] = None

class LeadResponse(BaseModel):
    id: str
    name: str
    phone: str
    email: Optional[str] = None
    source: str
    enterprise: Optional[str] = None
    status: str
    score: Optional[int] = None
    classification: Optional[str] = None
    assigned_to: Optional[str] = None
    assigned_to_name: Optional[str] = None
    notes: Optional[str] = None
    last_interaction: Optional[datetime] = None
    created_at: datetime
    ai_summary: Optional[str] = None

class QualifyRequest(BaseModel):
    lead_id: str
    message: Optional[str] = None

class MessageRequest(BaseModel):
    lead_id: str
    message: str

# ===== AUTH ENDPOINTS =====

@api_router.post("/auth/register")
async def register(user: UserRegister, response: Response):
    email_lower = user.email.lower()
    existing = await db.users.find_one({"email": email_lower})
    if existing:
        raise HTTPException(status_code=400, detail="Email já cadastrado")
    
    user_doc = {
        "email": email_lower,
        "password_hash": hash_password(user.password),
        "name": user.name,
        "role": user.role,
        "active": True,
        "created_at": datetime.now(timezone.utc)
    }
    result = await db.users.insert_one(user_doc)
    user_id = str(result.inserted_id)
    
    access_token = create_access_token(user_id, email_lower)
    refresh_token = create_refresh_token(user_id)
    
    response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=900, path="/")
    response.set_cookie(key="refresh_token", value=refresh_token, httponly=True, secure=False, samesite="lax", max_age=604800, path="/")
    
    return {
        "id": user_id,
        "email": email_lower,
        "name": user.name,
        "role": user.role
    }

@api_router.post("/auth/login")
async def login(credentials: UserLogin, response: Response, request: Request):
    email_lower = credentials.email.lower()
    user = await db.users.find_one({"email": email_lower})
    if not user or not verify_password(credentials.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Email ou senha incorretos")
    
    user_id = str(user["_id"])
    access_token = create_access_token(user_id, email_lower)
    refresh_token = create_refresh_token(user_id)
    
    response.set_cookie(key="access_token", value=access_token, httponly=True, secure=False, samesite="lax", max_age=900, path="/")
    response.set_cookie(key="refresh_token", value=refresh_token, httponly=True, secure=False, samesite="lax", max_age=604800, path="/")
    
    return {
        "id": user_id,
        "email": user["email"],
        "name": user["name"],
        "role": user["role"]
    }

@api_router.post("/auth/logout")
async def logout(response: Response, current_user: dict = Depends(get_current_user)):
    response.delete_cookie(key="access_token", path="/")
    response.delete_cookie(key="refresh_token", path="/")
    return {"message": "Logout realizado com sucesso"}

@api_router.get("/auth/me")
async def get_me(current_user: dict = Depends(get_current_user)):
    return current_user

# ===== LEADS ENDPOINTS =====

@api_router.get("/leads")
async def get_leads(current_user: dict = Depends(get_current_user)):
    query = {}
    if current_user["role"] == "corretor":
        query["assigned_to"] = current_user["id"]
    
    leads_cursor = db.leads.find(query, {"_id": 0}).sort("created_at", -1)
    leads = await leads_cursor.to_list(1000)
    
    # Enrich with assigned_to_name
    for lead in leads:
        if lead.get("assigned_to"):
            broker = await db.users.find_one({"_id": ObjectId(lead["assigned_to"])}, {"name": 1})
            if broker:
                lead["assigned_to_name"] = broker["name"]
    
    return leads

@api_router.get("/leads/{lead_id}")
async def get_lead(lead_id: str, current_user: dict = Depends(get_current_user)):
    lead = await db.leads.find_one({"id": lead_id}, {"_id": 0})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    
    # Check permission
    if current_user["role"] == "corretor" and lead.get("assigned_to") != current_user["id"]:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    # Get conversation history
    conversations = await db.conversations.find({"lead_id": lead_id}, {"_id": 0}).sort("timestamp", 1).to_list(100)
    lead["conversations"] = conversations
    
    return lead

@api_router.post("/leads")
async def create_lead(lead: LeadCreate, current_user: dict = Depends(get_current_user)):
    import uuid
    lead_id = str(uuid.uuid4())
    lead_doc = {
        "id": lead_id,
        "name": lead.name,
        "phone": lead.phone,
        "email": lead.email,
        "source": lead.source,
        "enterprise": lead.enterprise,
        "status": "novo",
        "score": None,
        "classification": None,
        "assigned_to": None,
        "notes": lead.notes,
        "created_at": datetime.now(timezone.utc),
        "last_interaction": None,
        "ai_summary": None
    }
    await db.leads.insert_one(lead_doc)
    
    # Log creation event
    await db.events.insert_one({
        "lead_id": lead_id,
        "type": "creation",
        "title": "Lead criado no sistema",
        "description": f"Origem: {lead.source}",
        "user_id": current_user.get("id") or current_user.get("_id"),
        "user_name": current_user.get("name", "Sistema"),
        "timestamp": datetime.now(timezone.utc)
    })
    
    # Create global notification for new lead
    await db.notifications.insert_one({
        "user_id": None,  # Global notification
        "type": "new_lead",
        "title": "Novo Lead Recebido",
        "message": f"{lead.name} - {lead.source}",
        "lead_id": lead_id,
        "read": False,
        "timestamp": datetime.now(timezone.utc)
    })
    
    lead_doc.pop("_id", None)
    return lead_doc

@api_router.patch("/leads/{lead_id}")
async def update_lead(lead_id: str, update: LeadUpdate, current_user: dict = Depends(get_current_user)):
    lead = await db.leads.find_one({"id": lead_id})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    
    update_data = {k: v for k, v in update.dict(exclude_unset=True).items() if v is not None}
    
    # Track events for changes
    if update_data:
        # Status change event
        if "status" in update_data and update_data["status"] != lead.get("status"):
            await db.events.insert_one({
                "lead_id": lead_id,
                "type": "status_change",
                "title": f"Status alterado para: {update_data['status']}",
                "description": f"De: {lead.get('status', 'N/A')} → Para: {update_data['status']}",
                "user_id": current_user.get("id") or current_user.get("_id"),
                "user_name": current_user.get("name", "Sistema"),
                "timestamp": datetime.now(timezone.utc)
            })
        
        # Assignment change event
        if "assigned_to" in update_data and update_data["assigned_to"] != lead.get("assigned_to"):
            broker = await db.users.find_one({"_id": ObjectId(update_data["assigned_to"])}, {"name": 1}) if update_data["assigned_to"] else None
            broker_name = broker["name"] if broker else "Ninguém"
            await db.events.insert_one({
                "lead_id": lead_id,
                "type": "assignment",
                "title": f"Lead atribuído a {broker_name}",
                "description": f"Responsável: {broker_name}",
                "user_id": current_user.get("id") or current_user.get("_id"),
                "user_name": current_user.get("name", "Sistema"),
                "timestamp": datetime.now(timezone.utc)
            })
            
            # Notify assigned broker
            if update_data["assigned_to"]:
                await db.notifications.insert_one({
                    "user_id": update_data["assigned_to"],
                    "type": "new_assignment",
                    "title": "Novo Lead Atribuído",
                    "message": f"Você recebeu o lead {lead['name']}",
                    "lead_id": lead_id,
                    "read": False,
                    "timestamp": datetime.now(timezone.utc)
                })
        
        await db.leads.update_one({"id": lead_id}, {"$set": update_data})
    
    updated_lead = await db.leads.find_one({"id": lead_id}, {"_id": 0})
    return updated_lead

# ===== AI QUALIFICATION ENDPOINTS =====

@api_router.post("/ai/qualify")
async def qualify_lead(request: QualifyRequest, current_user: dict = Depends(get_current_user)):
    lead = await db.leads.find_one({"id": request.lead_id})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    
    # Initialize Claude chat
    chat = LlmChat(
        api_key=os.environ['EMERGENT_LLM_KEY'],
        session_id=f"lead_{request.lead_id}",
        system_message="""Você é um assistente de IA especializado em qualificação de leads imobiliários no Brasil.
Seu objetivo é analisar o lead e retornar uma análise estruturada em JSON.

Critérios de classificação:
- QUENTE: Alta intenção de compra, orçamento definido, prazo curto (até 3 meses)
- MORNO: Interesse real, ainda analisando opções, prazo médio (3-12 meses)
- FRIO: Apenas pesquisando, sem urgência, prazo longo ou indefinido

IMPORTANTE: Responda APENAS com um JSON válido (sem markdown), no formato exato:
{
  "score": <número de 0 a 100>,
  "classification": "<QUENTE|MORNO|FRIO>",
  "intencao_compra": "<descrição>",
  "faixa_valor": "<faixa estimada>",
  "prazo_compra": "<urgente|medio|longo>",
  "regiao_interesse": "<região>",
  "forma_pagamento": "<financiamento|vista|fgts|nao_identificado>",
  "resumo": "<resumo de 2-3 linhas>"
}"""
    ).with_model("anthropic", "claude-sonnet-4-6")
    
    # Get conversation history
    history = await db.conversations.find({"lead_id": request.lead_id}, {"_id": 0}).sort("timestamp", 1).to_list(100)
    
    # Build context
    context = f"""Lead: {lead['name']}
Telefone: {lead['phone']}
Origem: {lead['source']}
Empreendimento de interesse: {lead.get('enterprise', 'Não especificado')}
"""
    
    if history:
        context += "\n\nHistórico de conversas:\n"
        for conv in history:
            context += f"{conv['role']}: {conv['message']}\n"
    
    if request.message:
        context += f"\n\nNova mensagem do lead: {request.message}"
    
    # Get AI response
    user_message = UserMessage(text=f"{context}\n\nAnalise este lead e retorne o JSON estruturado conforme especificado.")
    ai_response = await chat.send_message(user_message)
    
    # Parse JSON response from AI
    import json as json_module
    import re
    
    classification = "morno"
    score = 50
    ai_data = {}
    summary_text = ai_response
    
    try:
        # Try to extract JSON from response (in case it has markdown code blocks)
        json_match = re.search(r'\{[\s\S]*\}', ai_response)
        if json_match:
            ai_data = json_module.loads(json_match.group(0))
            score = int(ai_data.get('score', 50))
            classification = ai_data.get('classification', 'MORNO').lower()
            summary_text = ai_data.get('resumo', ai_response)
            # Ensure valid classification
            if classification not in ['quente', 'morno', 'frio']:
                classification = 'morno'
    except Exception as e:
        logger.warning(f"Failed to parse AI JSON response: {e}")
    
    # Update lead
    await db.leads.update_one(
        {"id": request.lead_id},
        {
            "$set": {
                "status": "qualificado",
                "classification": classification,
                "score": score,
                "ai_summary": summary_text,
                "ai_data": ai_data,
                "last_interaction": datetime.now(timezone.utc)
            }
        }
    )
    
    # Save conversation
    if request.message:
        await db.conversations.insert_one({
            "lead_id": request.lead_id,
            "role": "lead",
            "message": request.message,
            "timestamp": datetime.now(timezone.utc)
        })
    
    await db.conversations.insert_one({
        "lead_id": request.lead_id,
        "role": "ai",
        "message": summary_text,
        "timestamp": datetime.now(timezone.utc)
    })
    
    # Log event for timeline
    await db.events.insert_one({
        "lead_id": request.lead_id,
        "type": "ai_qualification",
        "title": f"IA qualificou lead como {classification.upper()}",
        "description": f"Score: {score}/100",
        "metadata": ai_data,
        "user_id": current_user.get("id") or current_user.get("_id"),
        "user_name": current_user.get("name", "Sistema"),
        "timestamp": datetime.now(timezone.utc)
    })
    
    # Create notification for hot leads
    if classification == "quente":
        await db.notifications.insert_one({
            "user_id": lead.get("assigned_to"),
            "type": "hot_lead",
            "title": "Lead Quente Detectado!",
            "message": f"{lead['name']} foi classificado como QUENTE (Score: {score})",
            "lead_id": request.lead_id,
            "read": False,
            "timestamp": datetime.now(timezone.utc)
        })
    
    return {
        "classification": classification,
        "score": score,
        "summary": summary_text,
        "ai_data": ai_data
    }

@api_router.post("/ai/chat")
async def chat_with_lead(request: MessageRequest, current_user: dict = Depends(get_current_user)):
    lead = await db.leads.find_one({"id": request.lead_id})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    
    # Initialize Claude chat
    chat = LlmChat(
        api_key=os.environ['EMERGENT_LLM_KEY'],
        session_id=f"lead_{request.lead_id}",
        system_message="Você é um assistente virtual da construtora. Seja cordial, profissional e ajude o cliente com informações sobre os empreendimentos."
    ).with_model("anthropic", "claude-sonnet-4-6")
    
    # Save user message
    await db.conversations.insert_one({
        "lead_id": request.lead_id,
        "role": "lead",
        "message": request.message,
        "timestamp": datetime.now(timezone.utc)
    })
    
    # Get AI response
    user_message = UserMessage(text=request.message)
    ai_response = await chat.send_message(user_message)
    
    # Save AI response
    await db.conversations.insert_one({
        "lead_id": request.lead_id,
        "role": "ai",
        "message": ai_response,
        "timestamp": datetime.now(timezone.utc)
    })
    
    # Update last interaction
    await db.leads.update_one(
        {"id": request.lead_id},
        {"$set": {"last_interaction": datetime.now(timezone.utc)}}
    )
    
    return {"message": ai_response}

# ===== DASHBOARD ENDPOINTS =====

@api_router.get("/dashboard/stats")
async def get_dashboard_stats(current_user: dict = Depends(get_current_user)):
    query = {}
    if current_user["role"] == "corretor":
        query["assigned_to"] = current_user["id"]
    
    total_leads = await db.leads.count_documents(query)
    new_leads = await db.leads.count_documents({**query, "status": "novo"})
    qualified_leads = await db.leads.count_documents({**query, "status": "qualificado"})
    hot_leads = await db.leads.count_documents({**query, "classification": "quente"})
    warm_leads = await db.leads.count_documents({**query, "classification": "morno"})
    cold_leads = await db.leads.count_documents({**query, "classification": "frio"})
    
    # Leads by status
    pipeline = [
        {"$match": query},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}}
    ]
    status_counts = await db.leads.aggregate(pipeline).to_list(100)
    
    # Leads by source
    pipeline = [
        {"$match": query},
        {"$group": {"_id": "$source", "count": {"$sum": 1}}}
    ]
    source_counts = await db.leads.aggregate(pipeline).to_list(100)
    
    # Broker ranking
    if current_user["role"] in ["admin", "diretoria"]:
        pipeline = [
            {"$match": {"assigned_to": {"$ne": None}}},
            {"$group": {"_id": "$assigned_to", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}},
            {"$limit": 10}
        ]
        broker_stats = await db.leads.aggregate(pipeline).to_list(100)
        
        # Enrich with broker names
        for stat in broker_stats:
            broker = await db.users.find_one({"_id": ObjectId(stat["_id"])}, {"name": 1})
            if broker:
                stat["name"] = broker["name"]
    else:
        broker_stats = []
    
    return {
        "total_leads": total_leads,
        "new_leads": new_leads,
        "qualified_leads": qualified_leads,
        "hot_leads": hot_leads,
        "warm_leads": warm_leads,
        "cold_leads": cold_leads,
        "conversion_rate": round((qualified_leads / total_leads * 100) if total_leads > 0 else 0, 1),
        "avg_response_time": "2.5h",
        "status_distribution": status_counts,
        "source_distribution": source_counts,
        "broker_ranking": broker_stats
    }

# ===== BROKER ENDPOINTS =====

@api_router.get("/brokers")
async def get_brokers(current_user: dict = Depends(get_current_user)):
    if current_user["role"] not in ["admin", "diretoria"]:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    brokers = await db.users.find({"role": "corretor"}, {"_id": 0, "password_hash": 0}).to_list(1000)
    
    # Add lead counts
    for broker in brokers:
        broker["lead_count"] = await db.leads.count_documents({"assigned_to": broker["id"]})
    
    return brokers

# ===== DISTRIBUTION ENDPOINT =====

@api_router.post("/distribution/assign/{lead_id}")
async def assign_lead(lead_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["role"] not in ["admin", "diretoria"]:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    # Get active brokers
    brokers = await db.users.find({"role": "corretor", "active": True}, {"_id": 1}).to_list(1000)
    if not brokers:
        raise HTTPException(status_code=400, detail="Nenhum corretor disponível")
    
    # Simple round-robin: find broker with least leads
    broker_loads = []
    for broker in brokers:
        broker_id = str(broker["_id"])
        count = await db.leads.count_documents({"assigned_to": broker_id})
        broker_loads.append((broker_id, count))
    
    broker_loads.sort(key=lambda x: x[1])
    selected_broker = broker_loads[0][0]
    
    # Assign lead
    await db.leads.update_one(
        {"id": lead_id},
        {"$set": {"assigned_to": selected_broker}}
    )
    
    return {"assigned_to": selected_broker}

# ===== TIMELINE ENDPOINTS =====

@api_router.get("/leads/{lead_id}/timeline")
async def get_lead_timeline(lead_id: str, current_user: dict = Depends(get_current_user)):
    lead = await db.leads.find_one({"id": lead_id})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    
    # Get all events
    events = await db.events.find({"lead_id": lead_id}, {"_id": 0}).sort("timestamp", -1).to_list(200)
    
    # Get conversations
    conversations = await db.conversations.find({"lead_id": lead_id}, {"_id": 0}).sort("timestamp", -1).to_list(200)
    
    # Combine into a single timeline
    timeline = []
    
    # Add creation event
    timeline.append({
        "type": "creation",
        "title": "Lead criado",
        "description": f"Origem: {lead.get('source', 'N/A')}",
        "icon": "user-plus",
        "timestamp": lead.get("created_at"),
    })
    
    # Add events
    for event in events:
        timeline.append({
            "type": event.get("type"),
            "title": event.get("title"),
            "description": event.get("description"),
            "metadata": event.get("metadata"),
            "user_name": event.get("user_name"),
            "icon": "activity",
            "timestamp": event.get("timestamp"),
        })
    
    # Add conversations
    for conv in conversations:
        timeline.append({
            "type": "conversation",
            "title": f"Mensagem ({'IA' if conv['role'] == 'ai' else 'Lead'})",
            "description": conv.get("message", "")[:200] + ("..." if len(conv.get("message", "")) > 200 else ""),
            "role": conv.get("role"),
            "icon": "message",
            "timestamp": conv.get("timestamp"),
        })
    
    # Sort by timestamp descending
    timeline.sort(key=lambda x: x.get("timestamp") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    
    return {"lead": {"id": lead["id"], "name": lead["name"], "phone": lead["phone"]}, "timeline": timeline}


# ===== AI PREDICTION ENDPOINT =====

@api_router.get("/ai/predict")
async def predict_lead_conversions(current_user: dict = Depends(get_current_user)):
    """Analisa leads e prevê probabilidade de conversão usando IA"""
    
    query = {}
    if current_user["role"] == "corretor":
        query["assigned_to"] = current_user["id"]
    
    # Get leads with scores (qualified ones)
    leads = await db.leads.find(
        {**query, "classification": {"$in": ["quente", "morno"]}, "score": {"$ne": None}},
        {"_id": 0}
    ).sort("score", -1).limit(10).to_list(10)
    
    if not leads:
        return {"predictions": [], "insights": "Nenhum lead qualificado disponível para análise preditiva."}
    
    # Build summary for AI
    leads_summary = "\n".join([
        f"- {l['name']}: classificação={l.get('classification', 'N/A')}, score={l.get('score', 0)}, origem={l.get('source', 'N/A')}, empreendimento={l.get('enterprise', 'N/A')}"
        for l in leads
    ])
    
    chat = LlmChat(
        api_key=os.environ['EMERGENT_LLM_KEY'],
        session_id=f"predict_{current_user.get('id', 'admin')}",
        system_message="""Você é um analista de dados especializado em previsão de conversão de leads imobiliários no Brasil.
Sua função é analisar leads qualificados e prever a probabilidade de fechamento de venda.

Responda APENAS em JSON válido (sem markdown), no formato:
{
  "predictions": [
    {"name": "<nome>", "probability": <0-100>, "reason": "<razão curta>"}
  ],
  "insights": "<insight estratégico de 2-3 linhas para o time comercial>",
  "recommendations": ["<recomendação 1>", "<recomendação 2>"]
}"""
    ).with_model("anthropic", "claude-sonnet-4-6")
    
    user_message = UserMessage(text=f"""Analise os seguintes leads qualificados e preveja a probabilidade de conversão de cada um:

{leads_summary}

Retorne o JSON estruturado com as predições, insight estratégico e recomendações para o time comercial.""")
    
    try:
        ai_response = await chat.send_message(user_message)
        
        import json as json_module
        import re
        
        json_match = re.search(r'\{[\s\S]*\}', ai_response)
        if json_match:
            ai_data = json_module.loads(json_match.group(0))
            
            # Enrich predictions with lead data
            predictions = ai_data.get("predictions", [])
            for pred in predictions:
                lead = next((l for l in leads if l["name"] == pred.get("name")), None)
                if lead:
                    pred["lead_id"] = lead["id"]
                    pred["phone"] = lead.get("phone")
                    pred["score"] = lead.get("score")
                    pred["classification"] = lead.get("classification")
                    pred["enterprise"] = lead.get("enterprise")
            
            return ai_data
    except Exception as e:
        logger.error(f"Error in AI prediction: {e}")
    
    # Fallback: return basic predictions based on score
    return {
        "predictions": [
            {
                "name": l["name"],
                "lead_id": l["id"],
                "probability": l.get("score", 0),
                "reason": f"Score baseado em classificação {l.get('classification', 'N/A')}",
                "phone": l.get("phone"),
                "score": l.get("score"),
                "classification": l.get("classification"),
                "enterprise": l.get("enterprise"),
            }
            for l in leads[:5]
        ],
        "insights": "Análise baseada em scoring básico. Leads com score >70 têm alta probabilidade de conversão.",
        "recommendations": ["Priorize contato com leads quentes", "Acompanhe leads mornos com follow-ups regulares"]
    }


# ===== NOTIFICATIONS ENDPOINTS =====

@api_router.get("/notifications")
async def get_notifications(current_user: dict = Depends(get_current_user)):
    """Retorna notificações do usuário"""
    user_id = current_user.get("id") or current_user.get("_id")
    
    # Get notifications for the user OR global (user_id=None)
    notifications = await db.notifications.find(
        {"$or": [{"user_id": user_id}, {"user_id": None}]},
        {"_id": 0}
    ).sort("timestamp", -1).limit(50).to_list(50)
    
    # Convert _id to id if present
    for notif in notifications:
        if "id" not in notif:
            notif["id"] = str(notif.get("_id", ""))
    
    unread_count = sum(1 for n in notifications if not n.get("read", False))
    
    return {"notifications": notifications, "unread_count": unread_count}


@api_router.post("/notifications/mark-all-read")
async def mark_all_notifications_read(current_user: dict = Depends(get_current_user)):
    """Marca todas as notificações como lidas"""
    user_id = current_user.get("id") or current_user.get("_id")
    
    await db.notifications.update_many(
        {"$or": [{"user_id": user_id}, {"user_id": None}], "read": False},
        {"$set": {"read": True}}
    )
    
    return {"success": True}

# ===== FOLLOW-UP IA ENDPOINTS =====

class FollowupGenerateRequest(BaseModel):
    lead_id: str
    tone: Optional[Literal["profissional", "amigavel", "urgente"]] = "profissional"
    channel: Optional[Literal["whatsapp", "email", "sms"]] = "whatsapp"
    context: Optional[str] = None

class FollowupSaveRequest(BaseModel):
    lead_id: str
    message: str
    channel: Literal["whatsapp", "email", "sms"]
    status: Optional[Literal["draft", "approved", "sent"]] = "approved"

@api_router.post("/ai/followup/generate")
async def generate_followup(request: FollowupGenerateRequest, current_user: dict = Depends(get_current_user)):
    """Gera mensagem personalizada de follow-up usando IA Claude"""
    lead = await db.leads.find_one({"id": request.lead_id})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    
    # Build rich context from lead data
    ai_data = lead.get("ai_data", {}) or {}
    
    lead_context = f"""Dados do Lead:
- Nome: {lead['name']}
- Empreendimento de interesse: {lead.get('enterprise', 'Não especificado')}
- Origem: {lead.get('source', 'N/A')}
- Classificação: {lead.get('classification', 'N/A')}
- Score: {lead.get('score', 'N/A')}/100
"""
    
    if ai_data:
        lead_context += f"""
Perfil identificado pela qualificação:
- Intenção: {ai_data.get('intencao_compra', 'N/A')}
- Faixa de valor: {ai_data.get('faixa_valor', 'N/A')}
- Prazo: {ai_data.get('prazo_compra', 'N/A')}
- Região de interesse: {ai_data.get('regiao_interesse', 'N/A')}
- Forma de pagamento: {ai_data.get('forma_pagamento', 'N/A')}
"""
    
    tone_descriptions = {
        "profissional": "tom profissional e formal, mas acolhedor",
        "amigavel": "tom amigável e conversacional, próximo",
        "urgente": "tom assertivo e com senso de urgência, destacando oportunidade limitada"
    }
    
    channel_descriptions = {
        "whatsapp": "mensagem de WhatsApp (até 4 linhas, com emojis pontuais)",
        "email": "email completo com saudação, corpo e assinatura",
        "sms": "SMS curto (até 160 caracteres, sem emojis)"
    }
    
    tone_desc = tone_descriptions.get(request.tone, tone_descriptions["profissional"])
    channel_desc = channel_descriptions.get(request.channel, channel_descriptions["whatsapp"])
    
    custom_context = f"\n\nContexto adicional fornecido pelo corretor: {request.context}" if request.context else ""
    
    chat = LlmChat(
        api_key=os.environ['EMERGENT_LLM_KEY'],
        session_id=f"followup_{request.lead_id}_{datetime.now(timezone.utc).timestamp()}",
        system_message=f"""Você é um especialista em vendas imobiliárias no Brasil, escrevendo mensagens de follow-up personalizadas.

Regras:
- Use {tone_desc}
- Formato: {channel_desc}
- Mensagem em português brasileiro
- Personalize com base nos dados do lead (nunca seja genérico)
- Cite o empreendimento específico quando disponível
- Adapte ao prazo de compra identificado
- Não invente preços ou condições específicas
- Termine com call-to-action claro (perguntar disponibilidade, agendar visita, etc)
- IMPORTANTE: Responda APENAS com o texto da mensagem, sem comentários, sem markdown, sem JSON wrapping."""
    ).with_model("anthropic", "claude-sonnet-4-6")
    
    user_message = UserMessage(text=f"""{lead_context}{custom_context}

Gere uma mensagem de follow-up personalizada para reengajar este lead.""")
    
    try:
        ai_message = await chat.send_message(user_message)
        # Clean up potential markdown wrappers
        ai_message = ai_message.strip()
        if ai_message.startswith('"') and ai_message.endswith('"'):
            ai_message = ai_message[1:-1]
        if ai_message.startswith('```') and ai_message.endswith('```'):
            ai_message = '\n'.join(ai_message.split('\n')[1:-1])
        
        return {
            "message": ai_message,
            "lead_name": lead["name"],
            "channel": request.channel,
            "tone": request.tone
        }
    except Exception as e:
        logger.error(f"Error generating followup: {e}")
        raise HTTPException(status_code=500, detail=f"Erro ao gerar mensagem: {str(e)}")


@api_router.post("/followups")
async def save_followup(request: FollowupSaveRequest, current_user: dict = Depends(get_current_user)):
    """Salva follow-up gerado/editado e marca como enviado (envia via Twilio se configurado)"""
    lead = await db.leads.find_one({"id": request.lead_id})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    
    # Send through whatsapp service (Twilio if configured, simulated otherwise)
    send_result = {"success": True, "simulated": True, "sid": None}
    if request.status == "sent":
        send_result = await send_whatsapp_message(lead["phone"], request.message, request.channel)
    
    import uuid
    followup_id = str(uuid.uuid4())
    followup_doc = {
        "id": followup_id,
        "lead_id": request.lead_id,
        "message": request.message,
        "channel": request.channel,
        "status": "sent" if send_result.get("success") else "error",
        "sent_by_id": current_user.get("id") or current_user.get("_id"),
        "sent_by_name": current_user.get("name", "Sistema"),
        "twilio_sid": send_result.get("sid"),
        "simulated": send_result.get("simulated", True),
        "created_at": datetime.now(timezone.utc),
        "sent_at": datetime.now(timezone.utc) if request.status == "sent" else None,
    }
    await db.followups.insert_one(followup_doc)
    
    delivery_tag = " (simulado)" if send_result.get("simulated") else " (Twilio)"
    await db.events.insert_one({
        "lead_id": request.lead_id,
        "type": "followup",
        "title": f"Follow-up enviado via {request.channel}{delivery_tag}",
        "description": request.message[:150] + ("..." if len(request.message) > 150 else ""),
        "metadata": {"channel": request.channel, "simulated": send_result.get("simulated", True), "full_message": request.message},
        "user_id": current_user.get("id") or current_user.get("_id"),
        "user_name": current_user.get("name", "Sistema"),
        "timestamp": datetime.now(timezone.utc)
    })
    
    await db.leads.update_one(
        {"id": request.lead_id},
        {"$set": {"last_interaction": datetime.now(timezone.utc)}}
    )
    
    followup_doc.pop("_id", None)
    return followup_doc


@api_router.get("/leads/{lead_id}/followups")
async def get_lead_followups(lead_id: str, current_user: dict = Depends(get_current_user)):
    """Lista histórico de follow-ups de um lead"""
    followups = await db.followups.find({"lead_id": lead_id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return {"followups": followups}

# ===== NURTURE SEQUENCES ENDPOINTS =====

NURTURE_TOUCHPOINTS = [
    {"day": 1, "label": "D+1", "tone": "amigavel", "purpose": "Primeiro contato após qualificação - se apresentar e oferecer ajuda"},
    {"day": 3, "label": "D+3", "tone": "amigavel", "purpose": "Reforço com diferencial do empreendimento e gatilho de interesse"},
    {"day": 7, "label": "D+7", "tone": "profissional", "purpose": "Compartilhar prova social ou nova informação relevante"},
    {"day": 15, "label": "D+15", "tone": "profissional", "purpose": "Reengajamento com proposta de valor concreta e chamada para visita"},
    {"day": 30, "label": "D+30", "tone": "urgente", "purpose": "Última cadência com senso de urgência e oferta limitada"},
]

class StartNurtureRequest(BaseModel):
    lead_id: str
    channel: Literal["whatsapp", "email", "sms"] = "whatsapp"
    demo_mode: Optional[bool] = False  # Se True, intervalos em minutos ao invés de dias

async def generate_nurture_message(lead: dict, touchpoint: dict, channel: str) -> str:
    """Gera mensagem para um touchpoint específico da sequência"""
    ai_data = lead.get("ai_data", {}) or {}
    
    lead_context = f"""Lead: {lead['name']}
Empreendimento: {lead.get('enterprise', 'Não especificado')}
Classificação: {lead.get('classification', 'N/A')}
Score: {lead.get('score', 'N/A')}
"""
    if ai_data:
        lead_context += f"""Intenção: {ai_data.get('intencao_compra', 'N/A')}
Faixa valor: {ai_data.get('faixa_valor', 'N/A')}
Prazo: {ai_data.get('prazo_compra', 'N/A')}
Região: {ai_data.get('regiao_interesse', 'N/A')}
"""
    
    channel_format = {
        "whatsapp": "mensagem de WhatsApp curta (3-4 linhas, com emojis pontuais)",
        "email": "email completo (saudação, corpo, assinatura)",
        "sms": "SMS muito curto (até 160 caracteres, sem emojis)"
    }
    
    chat = LlmChat(
        api_key=os.environ['EMERGENT_LLM_KEY'],
        session_id=f"nurture_{lead['id']}_{touchpoint['day']}",
        system_message=f"""Você é um especialista em nutrição de leads imobiliários no Brasil.
Está gerando a mensagem do touchpoint {touchpoint['label']} de uma sequência automática.

Tom: {touchpoint['tone']}
Formato: {channel_format[channel]}
Propósito deste touchpoint: {touchpoint['purpose']}

Regras:
- Personalize com base no lead (nunca seja genérico)
- Cite o empreendimento e prazo identificado quando relevante
- Não invente preços específicos
- Termine com CTA claro e adequado ao touchpoint
- IMPORTANTE: Responda APENAS o texto da mensagem, sem aspas, sem markdown."""
    ).with_model("anthropic", "claude-sonnet-4-6")
    
    response = await chat.send_message(UserMessage(text=f"{lead_context}\n\nGere a mensagem de nutrição para {touchpoint['label']}."))
    response = response.strip().strip('"').strip("'")
    if response.startswith('```'):
        response = '\n'.join(response.split('\n')[1:-1])
    return response


@api_router.post("/nurture/start")
async def start_nurture_sequence(request: StartNurtureRequest, current_user: dict = Depends(get_current_user)):
    """Inicia sequência automática de nutrição D+1, D+3, D+7, D+15, D+30 para um lead"""
    lead = await db.leads.find_one({"id": request.lead_id})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    
    # Check if there's already an active sequence
    existing = await db.nurture_sequences.find_one({"lead_id": request.lead_id, "status": "active"})
    if existing:
        raise HTTPException(status_code=400, detail="Lead já possui sequência ativa")
    
    import uuid
    import asyncio
    now = datetime.now(timezone.utc)
    
    # Generate all 5 messages with AI IN PARALLEL (asyncio.gather)
    async def safe_gen(tp_template):
        try:
            return await generate_nurture_message(lead, tp_template, request.channel)
        except Exception as e:
            logger.error(f"Failed to generate touchpoint {tp_template['day']}: {e}")
            return f"Mensagem do touchpoint {tp_template['label']} (a ser gerada)"
    
    messages = await asyncio.gather(*[safe_gen(tp) for tp in NURTURE_TOUCHPOINTS])
    
    touchpoints = []
    for tp_template, message in zip(NURTURE_TOUCHPOINTS, messages):
        delta = timedelta(minutes=tp_template["day"]) if request.demo_mode else timedelta(days=tp_template["day"])
        scheduled_for = now + delta
        
        touchpoints.append({
            "day": tp_template["day"],
            "label": tp_template["label"],
            "tone": tp_template["tone"],
            "channel": request.channel,
            "message": message,
            "scheduled_for": scheduled_for,
            "status": "pending",
            "sent_at": None,
        })
    
    sequence_id = str(uuid.uuid4())
    sequence_doc = {
        "id": sequence_id,
        "lead_id": request.lead_id,
        "status": "active",
        "touchpoints": touchpoints,
        "channel": request.channel,
        "demo_mode": request.demo_mode,
        "created_at": now,
        "created_by_id": current_user.get("id") or current_user.get("_id"),
        "created_by_name": current_user.get("name", "Sistema"),
        "stop_reason": None,
        "stopped_at": None,
    }
    await db.nurture_sequences.insert_one(sequence_doc)
    
    # Log event in timeline
    await db.events.insert_one({
        "lead_id": request.lead_id,
        "type": "nurture_started",
        "title": "Sequência de nutrição iniciada",
        "description": f"5 touchpoints agendados via {request.channel} (D+1, D+3, D+7, D+15, D+30)",
        "metadata": {"sequence_id": sequence_id, "channel": request.channel},
        "user_id": current_user.get("id") or current_user.get("_id"),
        "user_name": current_user.get("name", "Sistema"),
        "timestamp": now
    })
    
    sequence_doc.pop("_id", None)
    return sequence_doc


@api_router.get("/nurture/{lead_id}")
async def get_nurture_sequence(lead_id: str, current_user: dict = Depends(get_current_user)):
    """Retorna a sequência mais recente do lead (qualquer status)"""
    sequence = await db.nurture_sequences.find_one(
        {"lead_id": lead_id},
        {"_id": 0},
        sort=[("created_at", -1)]
    )
    return {"sequence": sequence}


@api_router.post("/nurture/{lead_id}/stop")
async def stop_nurture_sequence(lead_id: str, current_user: dict = Depends(get_current_user)):
    """Para sequência ativa manualmente"""
    sequence = await db.nurture_sequences.find_one({"lead_id": lead_id, "status": "active"})
    if not sequence:
        raise HTTPException(status_code=404, detail="Nenhuma sequência ativa encontrada")
    
    await db.nurture_sequences.update_one(
        {"id": sequence["id"]},
        {"$set": {
            "status": "stopped",
            "stop_reason": "manual",
            "stopped_at": datetime.now(timezone.utc)
        }}
    )
    
    await db.events.insert_one({
        "lead_id": lead_id,
        "type": "nurture_stopped",
        "title": "Sequência de nutrição interrompida manualmente",
        "description": "Sequência parada pelo time comercial",
        "user_id": current_user.get("id") or current_user.get("_id"),
        "user_name": current_user.get("name", "Sistema"),
        "timestamp": datetime.now(timezone.utc)
    })
    
    return {"success": True, "stop_reason": "manual"}


@api_router.post("/nurture/process")
async def process_pending_touchpoints(current_user: dict = Depends(get_current_user)):
    """Processa touchpoints pendentes que já passaram do scheduled_for (manual trigger / cron)"""
    if current_user["role"] not in ["admin", "diretoria"]:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    now = datetime.now(timezone.utc)
    active_sequences = await db.nurture_sequences.find({"status": "active"}, {"_id": 0}).to_list(1000)
    
    processed = 0
    for seq in active_sequences:
        # Check auto-stop conditions first
        lead = await db.leads.find_one({"id": seq["lead_id"]})
        if not lead:
            continue
        
        # Auto-stop if lead became hot OR has new conversation from lead role
        auto_stop_reason = None
        if lead.get("classification") == "quente":
            auto_stop_reason = "classification_hot"
        
        # Check if lead responded after sequence started
        lead_responses = await db.conversations.count_documents({
            "lead_id": seq["lead_id"],
            "role": "lead",
            "timestamp": {"$gt": seq["created_at"]}
        })
        if lead_responses > 0:
            auto_stop_reason = "lead_responded"
        
        if auto_stop_reason:
            await db.nurture_sequences.update_one(
                {"id": seq["id"]},
                {"$set": {
                    "status": "paused",
                    "stop_reason": auto_stop_reason,
                    "stopped_at": now
                }}
            )
            await db.events.insert_one({
                "lead_id": seq["lead_id"],
                "type": "nurture_auto_paused",
                "title": "Sequência pausada automaticamente",
                "description": "Lead respondeu" if auto_stop_reason == "lead_responded" else "Lead se tornou QUENTE",
                "user_id": current_user.get("id"),
                "user_name": "Sistema (auto)",
                "timestamp": now
            })
            continue
        
        # Process pending touchpoints
        updated_touchpoints = list(seq["touchpoints"])
        any_changes = False
        for i, tp in enumerate(updated_touchpoints):
            if tp["status"] == "pending":
                scheduled = tp["scheduled_for"]
                if isinstance(scheduled, str):
                    scheduled = datetime.fromisoformat(scheduled.replace("Z", "+00:00"))
                # MongoDB returns naive datetimes; normalize to UTC-aware for safe comparison
                if hasattr(scheduled, "tzinfo") and scheduled.tzinfo is None:
                    scheduled = scheduled.replace(tzinfo=timezone.utc)
                
                if scheduled <= now:
                    # Send it (create followup record)
                    import uuid
                    followup_id = str(uuid.uuid4())
                    await db.followups.insert_one({
                        "id": followup_id,
                        "lead_id": seq["lead_id"],
                        "message": tp["message"],
                        "channel": tp["channel"],
                        "status": "sent",
                        "source": "nurture_sequence",
                        "sequence_id": seq["id"],
                        "touchpoint_day": tp["day"],
                        "sent_by_id": "system",
                        "sent_by_name": "Sistema (Nutrição)",
                        "created_at": now,
                        "sent_at": now,
                    })
                    
                    # Log event
                    await db.events.insert_one({
                        "lead_id": seq["lead_id"],
                        "type": "nurture_touchpoint_sent",
                        "title": f"Touchpoint {tp['label']} enviado via {tp['channel']}",
                        "description": tp["message"][:150] + ("..." if len(tp["message"]) > 150 else ""),
                        "metadata": {"day": tp["day"], "channel": tp["channel"]},
                        "user_id": "system",
                        "user_name": "Sistema (Nutrição)",
                        "timestamp": now
                    })
                    
                    # Update lead last_interaction
                    await db.leads.update_one(
                        {"id": seq["lead_id"]},
                        {"$set": {"last_interaction": now}}
                    )
                    
                    updated_touchpoints[i]["status"] = "sent"
                    updated_touchpoints[i]["sent_at"] = now
                    any_changes = True
                    processed += 1
        
        if any_changes:
            # Check if all touchpoints sent → mark sequence as completed
            all_sent = all(tp["status"] == "sent" for tp in updated_touchpoints)
            update_data = {"touchpoints": updated_touchpoints}
            if all_sent:
                update_data["status"] = "completed"
                update_data["stopped_at"] = now
                update_data["stop_reason"] = "all_sent"
            
            await db.nurture_sequences.update_one({"id": seq["id"]}, {"$set": update_data})
    
    return {"processed": processed, "sequences_checked": len(active_sequences)}


@api_router.get("/nurture")
async def list_active_sequences(current_user: dict = Depends(get_current_user)):
    """Lista todas as sequências ativas (para diretoria/admin)"""
    if current_user["role"] not in ["admin", "diretoria"]:
        raise HTTPException(status_code=403, detail="Sem permissão")
    
    sequences = await db.nurture_sequences.find(
        {"status": {"$in": ["active", "paused"]}},
        {"_id": 0}
    ).sort("created_at", -1).to_list(100)
    
    # Enrich with lead info
    for seq in sequences:
        lead = await db.leads.find_one({"id": seq["lead_id"]}, {"_id": 0, "name": 1, "phone": 1, "classification": 1})
        if lead:
            seq["lead_name"] = lead.get("name")
            seq["lead_phone"] = lead.get("phone")
            seq["lead_classification"] = lead.get("classification")
    
    return {"sequences": sequences}

# ===== STARTUP EVENTS =====

@app.on_event("startup")
async def startup_event():
    # Create indexes
    await db.users.create_index("email", unique=True)
    await db.leads.create_index("id", unique=True)
    await db.leads.create_index("assigned_to")
    await db.conversations.create_index("lead_id")
    await db.events.create_index("lead_id")
    await db.events.create_index("timestamp")
    await db.notifications.create_index("user_id")
    await db.notifications.create_index("timestamp")
    await db.followups.create_index("lead_id")
    await db.followups.create_index("created_at")
    await db.nurture_sequences.create_index("lead_id")
    await db.nurture_sequences.create_index("status")
    
    # Seed admin
    admin_email = os.environ.get("ADMIN_EMAIL", "admin@orquestrador.com")
    admin_password = os.environ.get("ADMIN_PASSWORD", "Admin@2026")
    existing_admin = await db.users.find_one({"email": admin_email})
    
    if existing_admin is None:
        admin_doc = {
            "email": admin_email,
            "password_hash": hash_password(admin_password),
            "name": "Administrador",
            "role": "admin",
            "active": True,
            "created_at": datetime.now(timezone.utc)
        }
        result = await db.users.insert_one(admin_doc)
        admin_id = str(result.inserted_id)
        await db.users.update_one({"_id": result.inserted_id}, {"$set": {"id": admin_id}})
    elif not verify_password(admin_password, existing_admin["password_hash"]):
        await db.users.update_one(
            {"email": admin_email},
            {"$set": {"password_hash": hash_password(admin_password)}}
        )
    
    # Seed brokers if none exist
    broker_count = await db.users.count_documents({"role": "corretor"})
    if broker_count == 0:
        brokers = [
            {"email": "carlos.silva@orquestrador.com", "name": "Carlos Silva", "password": "corretor123"},
            {"email": "ana.santos@orquestrador.com", "name": "Ana Santos", "password": "corretor123"},
            {"email": "pedro.oliveira@orquestrador.com", "name": "Pedro Oliveira", "password": "corretor123"},
            {"email": "mariana.costa@orquestrador.com", "name": "Mariana Costa", "password": "corretor123"},
        ]
        for broker_data in brokers:
            broker_doc = {
                "email": broker_data["email"],
                "password_hash": hash_password(broker_data["password"]),
                "name": broker_data["name"],
                "role": "corretor",
                "active": True,
                "created_at": datetime.now(timezone.utc)
            }
            result = await db.users.insert_one(broker_doc)
            broker_id = str(result.inserted_id)
            await db.users.update_one({"_id": result.inserted_id}, {"$set": {"id": broker_id}})
    
    # Seed leads if none exist
    lead_count = await db.leads.count_documents({})
    if lead_count == 0:
        import uuid
        brokers_list = await db.users.find({"role": "corretor"}, {"_id": 1}).to_list(1000)
        broker_ids = [str(b["_id"]) for b in brokers_list]
        
        enterprises = [
            "Residencial Jardim das Acácias",
            "Condomínio Vista Verde",
            "Edifício Harmonia",
            "Residencial Parque Imperial",
            "Villa Toscana",
            "Condomínio Sunset Boulevard",
            "Residencial Aquarela",
            "Torres do Atlântico"
        ]
        
        sources = ["Facebook Ads", "Google Ads", "Instagram", "Indicação", "WhatsApp", "Site", "Evento"]
        statuses = ["novo", "ia_atendendo", "qualificado", "quente", "morno", "frio", "em_atendimento", "proposta"]
        classifications = ["quente", "morno", "frio", None]
        
        leads_data = [
            {"name": "João Silva", "phone": "(11) 98765-4321", "email": "joao.silva@email.com"},
            {"name": "Maria Oliveira", "phone": "(11) 97654-3210", "email": "maria.oliveira@email.com"},
            {"name": "Pedro Santos", "phone": "(21) 99876-5432", "email": "pedro.santos@email.com"},
            {"name": "Ana Costa", "phone": "(11) 96543-2109", "email": "ana.costa@email.com"},
            {"name": "Lucas Ferreira", "phone": "(47) 98765-1234", "email": "lucas.ferreira@email.com"},
            {"name": "Juliana Lima", "phone": "(11) 95432-1098", "email": "juliana.lima@email.com"},
            {"name": "Rafael Alves", "phone": "(21) 94321-0987", "email": "rafael.alves@email.com"},
            {"name": "Camila Rocha", "phone": "(11) 93210-9876", "email": "camila.rocha@email.com"},
            {"name": "Fernando Souza", "phone": "(85) 92109-8765", "email": "fernando.souza@email.com"},
            {"name": "Patricia Martins", "phone": "(11) 91098-7654", "email": "patricia.martins@email.com"},
            {"name": "Roberto Nascimento", "phone": "(11) 99887-6543", "email": "roberto.nascimento@email.com"},
            {"name": "Gabriela Dias", "phone": "(21) 98776-5432", "email": "gabriela.dias@email.com"},
            {"name": "Thiago Moreira", "phone": "(11) 97665-4321", "email": "thiago.moreira@email.com"},
            {"name": "Beatriz Cardoso", "phone": "(47) 96554-3210", "email": "beatriz.cardoso@email.com"},
            {"name": "Rodrigo Pereira", "phone": "(11) 95443-2109", "email": "rodrigo.pereira@email.com"},
            {"name": "Amanda Ribeiro", "phone": "(21) 94332-1098", "email": "amanda.ribeiro@email.com"},
            {"name": "Marcelo Barbosa", "phone": "(11) 93221-0987", "email": "marcelo.barbosa@email.com"},
            {"name": "Fernanda Castro", "phone": "(85) 92110-9876", "email": "fernanda.castro@email.com"},
            {"name": "Bruno Gomes", "phone": "(11) 91009-8765", "email": "bruno.gomes@email.com"},
            {"name": "Leticia Monteiro", "phone": "(11) 99998-7654", "email": "leticia.monteiro@email.com"},
            {"name": "André Ramos", "phone": "(21) 98887-6543", "email": "andre.ramos@email.com"},
            {"name": "Vanessa Freitas", "phone": "(11) 97776-5432", "email": "vanessa.freitas@email.com"},
            {"name": "Diego Mendes", "phone": "(47) 96665-4321", "email": "diego.mendes@email.com"},
            {"name": "Carla Teixeira", "phone": "(11) 95554-3210", "email": "carla.teixeira@email.com"},
            {"name": "Gustavo Correia", "phone": "(21) 94443-2109", "email": "gustavo.correia@email.com"},
            {"name": "Renata Pinto", "phone": "(11) 93332-1098", "email": "renata.pinto@email.com"},
            {"name": "Felipe Araújo", "phone": "(85) 92221-0987", "email": "felipe.araujo@email.com"},
            {"name": "Larissa Cunha", "phone": "(11) 91110-9876", "email": "larissa.cunha@email.com"},
            {"name": "Vinícius Nunes", "phone": "(11) 99009-8765", "email": "vinicius.nunes@email.com"},
            {"name": "Aline Campos", "phone": "(21) 98898-7654", "email": "aline.campos@email.com"},
        ]
        
        import random
        for i, lead_info in enumerate(leads_data):
            lead_id = str(uuid.uuid4())
            status = random.choice(statuses)
            classification = random.choice(classifications) if status in ["qualificado", "quente", "morno", "frio"] else None
            score = random.randint(30, 95) if classification else None
            
            lead_doc = {
                "id": lead_id,
                "name": lead_info["name"],
                "phone": lead_info["phone"],
                "email": lead_info["email"],
                "source": random.choice(sources),
                "enterprise": random.choice(enterprises),
                "status": status,
                "score": score,
                "classification": classification,
                "assigned_to": random.choice(broker_ids) if random.random() > 0.3 else None,
                "notes": "",
                "created_at": datetime.now(timezone.utc) - timedelta(days=random.randint(0, 30)),
                "last_interaction": datetime.now(timezone.utc) - timedelta(hours=random.randint(1, 72)) if random.random() > 0.5 else None,
                "ai_summary": None
            }
            await db.leads.insert_one(lead_doc)
    
    # Write test credentials
    os.makedirs("/app/memory", exist_ok=True)
    with open("/app/memory/test_credentials.md", "w") as f:
        f.write("# Credenciais de Teste - Orquestrador de Leads\n\n")
        f.write("## Admin\n")
        f.write(f"- Email: {admin_email}\n")
        f.write(f"- Senha: {admin_password}\n")
        f.write(f"- Role: admin\n\n")
        f.write("## Corretores\n")
        f.write("- Email: carlos.silva@orquestrador.com\n")
        f.write("- Senha: corretor123\n")
        f.write("- Role: corretor\n\n")
        f.write("## Endpoints\n")
        f.write("- POST /api/auth/login\n")
        f.write("- POST /api/auth/register\n")
        f.write("- GET /api/auth/me\n")
        f.write("- GET /api/leads\n")
        f.write("- POST /api/ai/qualify\n")
        f.write("- GET /api/dashboard/stats\n")
    
    # Start background scheduler for nurture cron job
    start_scheduler(db)
    logger.info(f"Twilio WhatsApp: {'CONFIGURED (real send)' if is_twilio_configured() else 'NOT CONFIGURED (simulated)'}")

@app.on_event("shutdown")
async def shutdown_db_client():
    stop_scheduler()
    client.close()

# Include router and middleware
app.include_router(api_router)

FRONTEND_URL = os.environ.get('FRONTEND_URL', 'http://localhost:3000')
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=[FRONTEND_URL],
    allow_methods=["*"],
    allow_headers=["*"],
)
