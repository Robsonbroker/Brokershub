# 🚀 Guia Completo de Deploy

Este documento contém instruções detalhadas para fazer deploy do **Orquestrador de Leads Imobiliários** em diferentes ambientes.

---

## 📋 Índice
1. [Pré-requisitos](#pré-requisitos)
2. [Deploy em VPS Ubuntu/Debian (Recomendado)](#deploy-em-vps-ubuntudebian)
3. [Deploy com Docker Compose](#deploy-com-docker-compose)
4. [Deploy em Vercel + Railway](#deploy-em-vercel--railway)
5. [Configurar Domínio Próprio + SSL](#configurar-domínio-próprio--ssl)
6. [Migração de emergentintegrations para Anthropic SDK](#migração-de-emergentintegrations)
7. [Troubleshooting](#troubleshooting)

---

## Pré-requisitos

### Para todos os tipos de deploy
- Chave Anthropic API: https://console.anthropic.com (criar conta + adicionar billing)
- (Opcional) Conta Twilio: https://www.twilio.com (sandbox grátis para testes)
- Domínio próprio (recomendado para produção)

### Para VPS
- Servidor Ubuntu 22.04+ ou Debian 12+ (mínimo 2GB RAM, 2 vCPUs)
- Acesso SSH root ou sudo
- Domínio apontando para o IP do servidor (registro A no DNS)

---

## Deploy em VPS Ubuntu/Debian

### 1. Conectar via SSH
```bash
ssh root@seu-ip-vps
# Crie um usuário não-root se ainda não tiver
adduser deploy
usermod -aG sudo deploy
su - deploy
```

### 2. Instalar dependências do sistema
```bash
sudo apt update && sudo apt upgrade -y

# Python 3.11+
sudo apt install -y python3 python3-pip python3-venv

# Node.js 20 + Yarn
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
sudo npm install -g yarn

# Nginx + Supervisor + Git
sudo apt install -y nginx supervisor git curl

# MongoDB 6.0
curl -fsSL https://www.mongodb.org/static/pgp/server-6.0.asc | sudo gpg -o /usr/share/keyrings/mongodb-server-6.0.gpg --dearmor
echo "deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-6.0.gpg ] https://repo.mongodb.org/apt/ubuntu jammy/mongodb-org/6.0 multiverse" | sudo tee /etc/apt/sources.list.d/mongodb-org-6.0.list
sudo apt update
sudo apt install -y mongodb-org
sudo systemctl start mongod
sudo systemctl enable mongod

# Verificar MongoDB
sudo systemctl status mongod
```

### 3. Clonar o repositório
```bash
sudo mkdir -p /var/www
cd /var/www
sudo git clone https://github.com/SEU-USUARIO/orquestrador-leads.git
sudo chown -R deploy:deploy /var/www/orquestrador-leads
cd orquestrador-leads
```

### 4. Configurar Backend
```bash
cd /var/www/orquestrador-leads/backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install anthropic  # SDK oficial Claude
```

⚠️ **IMPORTANTE**: Faça a [migração de emergentintegrations](#migração-de-emergentintegrations) antes de prosseguir.

Configure as variáveis de ambiente:
```bash
cp .env.example .env
nano .env
```

Edite com seus valores reais:
```env
MONGO_URL=mongodb://localhost:27017
DB_NAME=orquestrador_prod
JWT_SECRET=GERE_UMA_CHAVE_FORTE_DE_64_CARACTERES_AQUI
ADMIN_EMAIL=admin@suaempresa.com
ADMIN_PASSWORD=SenhaForte@2026!
FRONTEND_URL=https://seu-dominio.com
ANTHROPIC_API_KEY=sk-ant-api03-SUA_CHAVE_AQUI

# Twilio (opcional)
TWILIO_ACCOUNT_SID=ACxxxx
TWILIO_AUTH_TOKEN=xxxx
TWILIO_WHATSAPP_FROM=whatsapp:+14155238886
```

Gere JWT_SECRET seguro:
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

### 5. Configurar Frontend
```bash
cd /var/www/orquestrador-leads/frontend
yarn install
cp .env.example .env
nano .env
```

Edite:
```env
REACT_APP_BACKEND_URL=https://seu-dominio.com
```

Buildar para produção:
```bash
yarn build
# Cria pasta build/ otimizada
```

### 6. Configurar Supervisor (manter backend rodando)
```bash
sudo nano /etc/supervisor/conf.d/orquestrador-backend.conf
```

Cole:
```ini
[program:orquestrador-backend]
directory=/var/www/orquestrador-leads/backend
command=/var/www/orquestrador-leads/backend/venv/bin/uvicorn server:app --host 0.0.0.0 --port 8001 --workers 2
user=deploy
autostart=true
autorestart=true
stderr_logfile=/var/log/orquestrador-backend.err.log
stdout_logfile=/var/log/orquestrador-backend.out.log
environment=PATH="/var/www/orquestrador-leads/backend/venv/bin"
stopasgroup=true
killasgroup=true
```

Ativar:
```bash
sudo supervisorctl reread
sudo supervisorctl update
sudo supervisorctl start orquestrador-backend
sudo supervisorctl status orquestrador-backend
```

### 7. Configurar Nginx
```bash
sudo nano /etc/nginx/sites-available/orquestrador
```

Cole:
```nginx
server {
    listen 80;
    server_name seu-dominio.com www.seu-dominio.com;

    client_max_body_size 50M;

    # Frontend - React build
    location / {
        root /var/www/orquestrador-leads/frontend/build;
        try_files $uri $uri/ /index.html;
        
        # Cache para assets estáticos
        location ~* \.(js|css|png|jpg|jpeg|gif|ico|svg|woff|woff2)$ {
            expires 1y;
            add_header Cache-Control "public, immutable";
        }
    }

    # Backend API
    location /api {
        proxy_pass http://127.0.0.1:8001;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_cache_bypass $http_upgrade;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 90s;
    }
}
```

Ativar:
```bash
sudo ln -s /etc/nginx/sites-available/orquestrador /etc/nginx/sites-enabled/
sudo rm /etc/nginx/sites-enabled/default  # remover site default
sudo nginx -t
sudo systemctl restart nginx
```

### 8. Configurar SSL (HTTPS) com Let's Encrypt
```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d seu-dominio.com -d www.seu-dominio.com
# Siga as instruções: email, aceitar termos, redirect HTTP→HTTPS = SIM
```

Renovação automática (já configurada via cron pelo certbot):
```bash
sudo certbot renew --dry-run  # testar
```

### 9. Configurar Firewall
```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
```

### 10. Validar deploy
- Acesse `https://seu-dominio.com` → tela de login do Orquestrador
- Faça login com `admin@suaempresa.com` / senha do `.env`
- Verifique se Dashboard carrega com KPIs

---

## Deploy com Docker Compose

A forma mais rápida e portável.

### 1. Pré-requisitos
```bash
# Instalar Docker + Docker Compose
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
sudo usermod -aG docker $USER
# Logout e login novamente
```

### 2. Clonar e configurar
```bash
git clone https://github.com/SEU-USUARIO/orquestrador-leads.git
cd orquestrador-leads
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env

# Edite os .env com suas chaves
nano backend/.env
nano frontend/.env
```

### 3. Subir stack completa
```bash
docker-compose up -d
```

Isso sobe 4 containers:
- `mongodb` (porta 27017)
- `backend` (porta 8001)
- `frontend` (porta 3000)
- `nginx` (porta 80/443)

### 4. Ver logs
```bash
docker-compose logs -f
# Ou um serviço específico:
docker-compose logs -f backend
```

### 5. Parar/reiniciar
```bash
docker-compose down       # parar
docker-compose up -d      # iniciar
docker-compose restart    # reiniciar
docker-compose pull       # atualizar imagens
```

---

## Deploy em Vercel + Railway

Para quem quer **zero servidor** (PaaS):

### Frontend no Vercel
1. Push repositório para GitHub
2. https://vercel.com → New Project → Import GitHub repo
3. Root Directory: `frontend`
4. Framework: React
5. Build Command: `yarn build`
6. Output Directory: `build`
7. Environment Variables: `REACT_APP_BACKEND_URL=https://api.seu-dominio.com`
8. Deploy

### Backend no Railway
1. https://railway.app → New Project → Deploy from GitHub
2. Selecione o repositório
3. Adicione service: **MongoDB**
4. Adicione service: **FastAPI** apontando para `/backend`
5. Configure as variáveis de ambiente (todas do `.env.example`)
6. Domínio customizado: `api.seu-dominio.com`

**Custo estimado**: Vercel grátis + Railway $5-10/mês

---

## Migração de emergentintegrations

Se está migrando da plataforma Emergent, **OBRIGATÓRIO** substituir a biblioteca antes do deploy.

### Passo 1: Instalar SDK Anthropic
```bash
cd backend
source venv/bin/activate
pip install anthropic>=0.40.0
pip freeze > requirements.txt
```

### Passo 2: Editar `server.py`

**Remover** no topo do arquivo:
```python
from emergentintegrations.llm.chat import LlmChat, UserMessage
```

**Adicionar**:
```python
import anthropic
anthropic_client = anthropic.AsyncAnthropic(api_key=os.environ['ANTHROPIC_API_KEY'])
```

**Substituir todas chamadas** que tenham este padrão:
```python
chat = LlmChat(
    api_key=os.environ['EMERGENT_LLM_KEY'],
    session_id="...",
    system_message="..."
).with_model("anthropic", "claude-sonnet-4-6")
ai_response = await chat.send_message(UserMessage(text="..."))
```

Por:
```python
response = await anthropic_client.messages.create(
    model="claude-sonnet-4-5-20250929",
    max_tokens=2048,
    system="...",
    messages=[{"role": "user", "content": "..."}]
)
ai_response = response.content[0].text
```

### Passo 3: Atualizar `.env`
```env
# Remover:
# EMERGENT_LLM_KEY=...

# Adicionar:
ANTHROPIC_API_KEY=sk-ant-api03-...
```

### Passo 4: Testar
```bash
uvicorn server:app --reload
# Em outro terminal:
curl -X POST http://localhost:8001/api/auth/login -H "Content-Type: application/json" \
  -d '{"email":"admin@orquestrador.com","password":"Admin@2026"}'
```

---

## Configurar Domínio Próprio + SSL

### 1. No painel do seu registrar de domínio (Registro.br, GoDaddy, etc):
- Crie registro A: `@` → IP da sua VPS
- Crie registro A: `www` → IP da sua VPS

### 2. Aguarde propagação DNS (até 24h, geralmente 5-30min)
```bash
# Testar
dig seu-dominio.com
nslookup seu-dominio.com
```

### 3. Gerar certificado SSL gratuito
```bash
sudo certbot --nginx -d seu-dominio.com -d www.seu-dominio.com
```

---

## Backup Automático

### Script de backup do MongoDB
```bash
sudo nano /usr/local/bin/backup-orquestrador.sh
```

```bash
#!/bin/bash
BACKUP_DIR="/var/backups/orquestrador"
DATE=$(date +%Y%m%d_%H%M%S)
mkdir -p $BACKUP_DIR
mongodump --db orquestrador_prod --out $BACKUP_DIR/backup_$DATE
# Manter apenas últimos 7 backups
find $BACKUP_DIR -maxdepth 1 -type d -mtime +7 -exec rm -rf {} +
```

```bash
sudo chmod +x /usr/local/bin/backup-orquestrador.sh

# Agendar via cron diariamente às 3h da manhã
sudo crontab -e
# Adicionar:
0 3 * * * /usr/local/bin/backup-orquestrador.sh
```

---

## Troubleshooting

### Backend não inicia
```bash
sudo supervisorctl status orquestrador-backend
tail -f /var/log/orquestrador-backend.err.log
```

### Frontend não carrega
```bash
sudo nginx -t  # validar config
sudo systemctl status nginx
tail -f /var/log/nginx/error.log
```

### MongoDB sem conexão
```bash
sudo systemctl status mongod
sudo journalctl -u mongod -n 50
```

### CORS errors
- Verifique se `FRONTEND_URL` no `.env` do backend é exatamente igual ao domínio do frontend (com https://)
- Reinicie backend após editar `.env`: `sudo supervisorctl restart orquestrador-backend`

### Erro "Token expired" frequentemente
- Aumente tempo do JWT em `core/security.py` linha do `create_access_token`
- Cookies podem estar bloqueados se domínios diferentes (use mesmo domínio para frontend+backend)

### Claude API com erro 401
- Verifique se `ANTHROPIC_API_KEY` está correto no `.env`
- Confirme billing ativo em https://console.anthropic.com
- Modelos válidos: `claude-sonnet-4-5-20250929`, `claude-opus-4-5-20250930`

### Twilio WhatsApp simulado (não envia real)
- Sistema entra em modo simulado se faltar qualquer variável Twilio
- Para envio real, configure os 3 valores: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM`
- Para sandbox, registre seu número em: https://console.twilio.com/us1/develop/sms/try-it-out/whatsapp-learn

---

## Atualização (Deploy de novas versões)

```bash
cd /var/www/orquestrador-leads
git pull origin main

# Backend
cd backend
source venv/bin/activate
pip install -r requirements.txt
sudo supervisorctl restart orquestrador-backend

# Frontend
cd ../frontend
yarn install
yarn build
# Nginx automaticamente serve a nova build (não precisa restart)

# Verificar
curl https://seu-dominio.com/api/dashboard/stats
```

---

## Monitoramento

### Logs em tempo real
```bash
# Backend
sudo tail -f /var/log/orquestrador-backend.out.log

# Nginx
sudo tail -f /var/log/nginx/access.log /var/log/nginx/error.log

# MongoDB
sudo journalctl -u mongod -f
```

### Métricas do sistema
```bash
htop                    # CPU/RAM
df -h                   # disco
sudo netstat -tulpn     # portas abertas
```

---

## 🆘 Suporte

Em caso de problemas, abra uma Issue no GitHub com:
- Sistema operacional + versão
- Logs do erro (backend + nginx)
- Passos para reproduzir
