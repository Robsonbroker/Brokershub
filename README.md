# 🏢 Orquestrador de Leads Imobiliários

> **Plataforma Inteligente de Orquestração de Leads para o Mercado Imobiliário Brasileiro**

Sistema SaaS completo para construtoras, imobiliárias e equipes comerciais, com IA Claude Sonnet 4.6, qualificação automática, distribuição inteligente, sequências de nutrição automatizadas (D+1, D+3, D+7, D+15, D+30), CRM Kanban com drag-and-drop e dashboard executivo.

## ✨ Funcionalidades

### 📊 Dashboard Executivo
- KPIs em tempo real (Total Leads, Qualificados, Quentes, Conversão)
- Gráficos modernos (BarChart, PieChart)
- Lead Scoring Preditivo com IA
- Ranking de Corretores

### 🎯 CRM Kanban
- 10 colunas de status (Novo Lead → Venda Realizada)
- **Drag-and-drop** entre colunas
- Busca em tempo real
- Modal com 4 abas: Detalhes, Histórico, Follow-up IA, Nutrição

### 🤖 IA Conversacional (Claude Sonnet 4.6)
- Qualificação automática com JSON estruturado
- Score 0-100 + classificação (Quente/Morno/Frio)
- Análise: intenção, faixa de valor, prazo, região, forma de pagamento
- Lead Scoring Preditivo com insights estratégicos

### 💬 Follow-up Automático
- Mensagens personalizadas geradas por IA
- 3 tons: profissional, amigável, urgente
- 3 canais: WhatsApp, Email, SMS
- Histórico completo de envios

### 🌱 Sequências de Nutrição
- 5 touchpoints automáticos (D+1, D+3, D+7, D+15, D+30)
- Geração paralela com asyncio.gather (~5s para 5 mensagens)
- Auto-pause se lead responder ou virar QUENTE
- Cron job automático (APScheduler 1min interval)
- Modo demo (intervalos em minutos)

### 👔 Área da Diretoria
- Receita Potencial, CAC, Taxa de Conversão
- Dashboard de Sequências Ativas com KPIs em tempo real
- Performance por corretor e canal
- Insights estratégicos

---

## 🚀 Instalação Rápida (Desenvolvimento Local)

### Pré-requisitos
- Python 3.11+
- Node.js 18+ e Yarn
- MongoDB 6.0+
- Chave Anthropic API (https://console.anthropic.com)

### 1. Clonar o repositório
```bash
git clone https://github.com/SEU-USUARIO/orquestrador-leads.git
cd orquestrador-leads
```

### 2. Configurar Backend
```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edite .env com suas credenciais
```

### 3. Configurar Frontend
```bash
cd ../frontend
yarn install
cp .env.example .env
# Edite .env com a URL do backend
```

### 4. Iniciar MongoDB
```bash
sudo systemctl start mongod
# OU via Docker:
docker run -d -p 27017:27017 --name mongodb mongo:6
```

### 5. Iniciar servidores
```bash
# Terminal 1 - Backend
cd backend && source venv/bin/activate
uvicorn server:app --reload --host 0.0.0.0 --port 8001

# Terminal 2 - Frontend
cd frontend && yarn start
```

Acesse: http://localhost:3000

### 🔑 Credenciais padrão
- **Admin**: `admin@orquestrador.com` / `Admin@2026`
- **Corretor**: `carlos.silva@orquestrador.com` / `corretor123`

---

## 🐳 Deploy com Docker (Recomendado)

```bash
git clone https://github.com/SEU-USUARIO/orquestrador-leads.git
cd orquestrador-leads
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
# Edite os arquivos .env com suas chaves

docker-compose up -d
```

Acesse: http://seu-servidor

📖 **Veja [DEPLOY.md](./DEPLOY.md) para instruções detalhadas de deploy em VPS, Vercel, Railway.**

---

## 📝 Migração: Emergent → Standalone

Se você está migrando da plataforma Emergent, precisa **substituir `emergentintegrations` pelo SDK oficial da Anthropic**.

### 1. Instalar SDK oficial
```bash
pip install anthropic
```

### 2. Substituir no `server.py`
```python
# Remover:
from emergentintegrations.llm.chat import LlmChat, UserMessage

# Adicionar:
import anthropic
anthropic_client = anthropic.AsyncAnthropic(api_key=os.environ['ANTHROPIC_API_KEY'])

# Substituir todas chamadas LlmChat por:
response = await anthropic_client.messages.create(
    model="claude-sonnet-4-5-20250929",
    max_tokens=2048,
    system="...",
    messages=[{"role": "user", "content": "..."}]
)
response_text = response.content[0].text
```

📖 Guia completo: [DEPLOY.md](./DEPLOY.md)

---

## 📊 Stack Tecnológica

**Backend**: FastAPI + Motor (MongoDB) + JWT/bcrypt + APScheduler + Anthropic SDK + Twilio
**Frontend**: React 19 + @dnd-kit + Recharts + Phosphor Icons + Tailwind + Shadcn UI
**Infra**: MongoDB 6 + Nginx + Docker

---

## 📜 Licença

Projeto proprietário. Todos os direitos reservados.
