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

## What's Been Implemented (27/02/2026)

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
