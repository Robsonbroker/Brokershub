from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

from fastapi import FastAPI, APIRouter, HTTPException, Request, Response, Depends
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field, ConfigDict, EmailStr
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone, timedelta
from bson import ObjectId
import os
import logging
import bcrypt
import jwt
import secrets
from emergentintegrations.llm.chat import LlmChat, UserMessage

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
    lead_doc.pop("_id", None)
    return lead_doc

@api_router.patch("/leads/{lead_id}")
async def update_lead(lead_id: str, update: LeadUpdate, current_user: dict = Depends(get_current_user)):
    lead = await db.leads.find_one({"id": lead_id})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    
    update_data = {k: v for k, v in update.dict(exclude_unset=True).items() if v is not None}
    if update_data:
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
Seu objetivo é identificar:
1. Intenção de compra (genuína ou apenas pesquisando)
2. Faixa de valor de interesse
3. Prazo para compra (urgente, médio prazo, longo prazo)
4. Região de interesse
5. Forma de pagamento preferida (financiamento, à vista, FGTS)

Classifique o lead em:
- QUENTE: Alta intenção, orçamento definido, prazo curto
- MORNO: Interesse real, mas ainda analisando opções
- FRIO: Apenas pesquisando, sem urgência

Forneça um score de 0 a 100 e um resumo conciso da qualificação."""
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
    user_message = UserMessage(text=f"{context}\n\nAnalise este lead e forneça: classificação (QUENTE/MORNO/FRIO), score (0-100), e resumo da qualificação.")
    ai_response = await chat.send_message(user_message)
    
    # Parse AI response and extract classification and score
    classification = "morno"
    score = 50
    
    response_lower = ai_response.lower()
    if "quente" in response_lower:
        classification = "quente"
        score = 80
    elif "frio" in response_lower:
        classification = "frio"
        score = 30
    
    # Update lead
    await db.leads.update_one(
        {"id": request.lead_id},
        {
            "$set": {
                "status": "qualificado",
                "classification": classification,
                "score": score,
                "ai_summary": ai_response,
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
        "message": ai_response,
        "timestamp": datetime.now(timezone.utc)
    })
    
    return {
        "classification": classification,
        "score": score,
        "summary": ai_response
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

# ===== STARTUP EVENTS =====

@app.on_event("startup")
async def startup_event():
    # Create indexes
    await db.users.create_index("email", unique=True)
    await db.leads.create_index("id", unique=True)
    await db.leads.create_index("assigned_to")
    await db.conversations.create_index("lead_id")
    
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

@app.on_event("shutdown")
async def shutdown_db_client():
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

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)
