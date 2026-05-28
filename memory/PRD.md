# PRD - Orquestrador de Leads Imobiliários

## Problema Original
Criar uma aplicação SaaS web moderna, profissional e responsiva para o mercado imobiliário brasileiro. Plataforma Inteligente de Orquestração de Leads Imobiliários para construtoras, imobiliárias e equipes comerciais. Foco em: governança comercial, inteligência de leads, distribuição automática, controle do funil, acompanhamento de corretores e qualificação automática por IA.

Visual premium semelhante a Kommo CRM, Hubspot, Pipedrive, Monday, RD Station CRM.

## Arquitetura e Stack
- **Backend**: FastAPI (Python) + MongoDB + JWT Auth (bcrypt) + Claude Sonnet 4.6 via Emergent LLM Key
- **Frontend**: React 19 + TailwindCSS + Shadcn UI + Recharts + Phosphor Icons
- **Autenticação**: Email/senha com JWT em cookies httpOnly
- **IA**: Claude Sonnet 4.6 via emergentintegrations para qualificação de leads

## User Personas
1. **Administrador**: Gestão completa do sistema, todos os dashboards e métricas
2. **Diretoria**: Visão estratégica, métricas de performance e ROI
3. **Corretor**: Gerenciamento de leads atribuídos, conversas e follow-ups

## Core Requirements (Estáticos)
- Dashboard Executivo com KPIs e gráficos
- CRM Kanban Visual com 10 colunas de status
- IA de Qualificação automática com scoring (Quente/Morno/Frio)
- Distribuição automática de leads para corretores (round-robin)
- Área específica para Corretores (Meus Leads)
- Painel da Diretoria com métricas estratégicas
- Login com email/senha (JWT)
- 30+ leads simulados brasileiros
- Design corporativo premium (azul navy + verde esmeralda)

## What's Been Implemented (27-28/02/2026)

### Backend (server.py)
- Sistema completo de autenticação JWT com bcrypt
- 5 endpoints de auth: register, login, logout, me, refresh
- CRUD completo de leads com filtros por role
- Integração Claude Sonnet 4.6 para qualificação (/api/ai/qualify e /api/ai/chat)
- Endpoint /api/dashboard/stats com agregações MongoDB
- Endpoint /api/brokers com lead counts
- Endpoint /api/distribution/assign para distribuição automática
- Seed automático: 1 admin + 4 corretores + 30 leads brasileiros realistas

### Frontend
- Login page com layout split (imagem + form)
- Dashboard Executivo: 4 KPI cards, 3 classification cards, BarChart (status) + PieChart (origem), Ranking de Corretores
- CRM Kanban: 10 colunas (Novo Lead, IA Atendendo, Qualificado, Quente, Morno, Frio, Em Atendimento, Proposta, Venda Realizada, Perdido), busca, modal de detalhes do lead
- IA de Qualificação: lista de leads disponíveis, chat com IA Claude, exibição de score e classificação, cards de features
- Corretores (Meus Leads): tabela completa com filtros, stats pessoais
- Diretoria: 3 KPI gradient cards (Receita, Conversão, CAC), Ranking de Performance, BarChart por canal, Insights Estratégicos
- Sidebar role-based dinâmico
- ProtectedRoute para rotas autenticadas
- AuthContext global

## Testes Realizados
- Iteração 1: Backend 14/14 pytest passou, Frontend 20% (CORS issue identificado)
- Iteração 2: Backend 100%, Frontend 100% (5/5 fluxos críticos) - CORS corrigido, withCredentials validado
- Iteração 3: Backend 24/24 pytest passou, Frontend 100% (4/4) - Validadas 4 novas features

## Iteração 3 - Novas Funcionalidades (28/02/2026)

### Score Real da IA (Item 2)
- Endpoint /api/ai/qualify agora pede JSON estruturado ao Claude
- Parser com regex + json.loads + fallback try/except
- ai_data dict salvo no lead com: score, classification, intencao_compra, faixa_valor, prazo_compra, regiao_interesse, forma_pagamento, resumo
- Modal do Kanban exibe ai_data em painel roxo dedicado

### Histórico Completo de Interações (Item 4)
- Nova collection `events` com eventos automáticos
- Endpoint /api/leads/{lead_id}/timeline combina events + conversations
- Eventos auto: creation, ai_qualification, status_change, assignment
- Componente LeadTimeline visual com ícones coloridos por tipo de evento
- Modal do Kanban com tabs Detalhes/Histórico Completo

### Lead Scoring Preditivo com IA (Item 5)
- Endpoint /api/ai/predict analisa leads qualificados com Claude Sonnet 4.6
- IA retorna: predictions array (nome, probability, reason), insights estratégicos, recommendations
- Fallback inteligente se Claude falhar (predictions baseadas em score)
- Componente PredictiveLeads no Dashboard com barras de probabilidade, ranking, insights
- Botão "Atualizar" para refresh manual

### Notificações em Tempo Real (Item 6)
- Nova collection `notifications` com user_id (ou null para global)
- Endpoint /api/notifications com unread_count
- Endpoint POST /api/notifications/mark-all-read
- Notificações automáticas: new_lead (global), hot_lead, new_assignment
- Componente NotificationBell na Topbar com:
  - Polling a cada 10s
  - Badge com contador de não lidas
  - Dropdown com lista
  - Mark all as read
  - Toast via sonner para novas notificações

## Credenciais
- Admin: admin@orquestrador.com / Admin@2026
- Corretor: carlos.silva@orquestrador.com / corretor123

## Prioritized Backlog (P0/P1/P2)

### P1 (próximas iterações)
- Drag-and-drop nos cards do Kanban
- Parseamento real do score retornado pelo Claude (JSON estruturado)
- Notificações em tempo real (WebSockets)
- Filtros avançados no Kanban (por corretor, origem, classificação)
- Histórico completo de interações por lead
- Sistema de tags personalizadas
- Dashboard mobile responsivo otimizado

### P2 (futuro)
- Brute-force lockout no login (5 tentativas)
- Rate limiting em endpoints de IA
- Modularização do server.py em routers separados
- Dark mode completo
- Exportação de relatórios (PDF/Excel)
- Integração com WhatsApp Business API
- Sistema de metas e gamificação para corretores
- Multi-tenancy (várias construtoras)
- API webhooks para integração com fontes externas de leads

## Iteração 4 - Follow-up IA (28/02/2026)

### Automação de Follow-up com IA
- Endpoint POST /api/ai/followup/generate gera mensagem personalizada com Claude Sonnet 4.6
- Parâmetros: tone (profissional/amigavel/urgente), channel (whatsapp/email/sms), context opcional
- IA usa ai_data do lead (intenção, valor, prazo, região) para personalização rica
- Endpoint POST /api/followups salva e dispara timeline event
- Endpoint GET /api/leads/{id}/followups retorna histórico
- Validação Pydantic com Literal types

### UI Follow-up
- Nova aba "Follow-up IA" no modal do Kanban (3 tabs total)
- FollowupGenerator com: dropdowns tom/canal, campo de contexto custom, botão Gerar com IA
- Mensagem gerada é editável antes do envio
- Histórico de follow-ups com ícones por canal (WhatsApp/email/SMS)
- Toast notifications via sonner

### Testes Iteração 4
- Backend: 32/32 pytest PASS
- Frontend E2E: 100% (login -> kanban -> modal 3 tabs -> gerar IA -> editar -> enviar -> histórico)

## Iteração 5 - Sequências Automáticas de Nutrição IA (28/02/2026)

### Sequências de Nutrição Automatizadas
- Endpoint POST /api/nurture/start gera 5 mensagens com Claude EM PARALELO (asyncio.gather) - ~5s ao invés de ~30s
- 5 touchpoints D+1, D+3, D+7, D+15, D+30 com tons progressivos (amigavel → profissional → urgente)
- Modo demo (intervalos em minutos) para apresentações
- Endpoint POST /api/nurture/{id}/stop para parar manualmente
- Endpoint POST /api/nurture/process processa touchpoints vencidos (cron simulado)
- Auto-pause: se lead virar QUENTE OU responder, sequência é pausada automaticamente
- Endpoint GET /api/nurture/{id} para detalhes e GET /api/nurture (lista) para admin
- Status: active | paused | stopped | completed
- Cada envio cria followup record + timeline event 'nurture_touchpoint_sent'

### UI Nutrição
- Nova aba "🌱 Nutrição" no modal do Kanban (4 tabs total)
- NurtureSequence: form de início (canal, demo_mode) com diagrama dos 5 touchpoints coloridos
- Timeline visual quando sequência ativa: cada touchpoint com badge D+N, tom, canal, scheduled_for, status, mensagem
- Botão "Processar pendentes" (admin) e "Parar Sequência"
- Cards coloridos para cada D (verde→azul→roxo→laranja→vermelho)

### Testes Iteração 5
- Backend: 44/44 pytest PASS (12 novos TestNurture)
- Frontend E2E: 100%
- 1 bug crítico corrigido pelo testing agent: tz-aware datetime comparison em /process
- Otimização aplicada: geração paralela com asyncio.gather (30s → 5s)

## Iteração 6 - Cron + WhatsApp Simulado + DnD Kanban + NurtureDashboard (28/02/2026)

### 5 Features Implementadas
1. **Modularização Parcial**: core/security.py (auth utilities), services/whatsapp.py (Twilio service), scheduler.py (APScheduler). server.py agora importa de core.security
2. **Cron Job Real**: APScheduler com IntervalTrigger(1min) processa nurture touchpoints automaticamente. Logs: "[CRON] Nurture: processed N touchpoints"
3. **Twilio WhatsApp (simulado)**: services/whatsapp.py detecta TWILIO_ACCOUNT_SID env. Sem credenciais retorna {success, sid: 'SIM_*', simulated: true}. Pronto para ativação real adicionando 3 env vars
4. **Drag-and-drop Kanban**: @dnd-kit/core integrado. PointerSensor distance=8. DragOverlay rotacionado. handleDragEnd com optimistic UI + revert + toast confirmação
5. **NurtureDashboard na Diretoria**: 3 KPIs (Ativas, Pausadas auto, Touchpoints enviados) + lista com progress bars. Polling 30s

### Testes Iteração 6
- Backend: 47/47 pytest PASS (86s)
- Frontend E2E: 100%
- 0 bugs encontrados

### Próximas Iterações
- Completar modularização: extrair routers/{auth,leads,ai,nurture}.py
- DRY: process_nurture_logic compartilhada entre cron e endpoint manual
- Ativar Twilio real (adicionar TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM no .env)
- Cleanup de dados de teste no NurtureDashboard
