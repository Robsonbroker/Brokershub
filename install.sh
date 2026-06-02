#!/usr/bin/env bash
# ============================================================
# Script de instalação automatizada
# Orquestrador de Leads Imobiliários
# Compatível com: Ubuntu 22.04+ / Debian 12+
# ============================================================
set -e

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

log() { echo -e "${GREEN}[$(date +%H:%M:%S)]${NC} $1"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
err() { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }

# ============================================================
# Validações iniciais
# ============================================================
[[ $EUID -eq 0 ]] && err "Não execute este script como root. Use um usuário com sudo."

command -v sudo >/dev/null 2>&1 || err "sudo é necessário."

log "🚀 Iniciando instalação do Orquestrador de Leads"
log "Sistema: $(lsb_release -d | cut -f2)"

read -p "Domínio (ex: orquestrador.suaempresa.com): " DOMAIN
read -p "Email do admin: " ADMIN_EMAIL
read -sp "Senha do admin: " ADMIN_PASSWORD
echo
read -p "ANTHROPIC_API_KEY (sk-ant-...): " ANTHROPIC_KEY

[[ -z "$DOMAIN" || -z "$ADMIN_EMAIL" || -z "$ADMIN_PASSWORD" || -z "$ANTHROPIC_KEY" ]] && err "Todos os campos são obrigatórios"

# ============================================================
# Etapa 1: Atualizar sistema
# ============================================================
log "📦 Atualizando sistema..."
sudo apt update && sudo apt upgrade -y

# ============================================================
# Etapa 2: Instalar dependências
# ============================================================
log "📦 Instalando dependências base..."
sudo apt install -y python3 python3-pip python3-venv nginx supervisor git curl gnupg lsb-release ca-certificates

log "📦 Instalando Node.js 20 + Yarn..."
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
sudo npm install -g yarn

log "📦 Instalando MongoDB 6.0..."
curl -fsSL https://www.mongodb.org/static/pgp/server-6.0.asc | sudo gpg -o /usr/share/keyrings/mongodb-server-6.0.gpg --dearmor --yes
UBUNTU_CODENAME=$(lsb_release -cs)
echo "deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-6.0.gpg ] https://repo.mongodb.org/apt/ubuntu ${UBUNTU_CODENAME}/mongodb-org/6.0 multiverse" | sudo tee /etc/apt/sources.list.d/mongodb-org-6.0.list >/dev/null
sudo apt update && sudo apt install -y mongodb-org
sudo systemctl enable --now mongod

# ============================================================
# Etapa 3: Configurar projeto
# ============================================================
PROJECT_DIR="/var/www/orquestrador-leads"
log "📁 Configurando diretório do projeto em $PROJECT_DIR..."

if [ ! -d "$PROJECT_DIR" ]; then
  err "Clone o repositório primeiro: sudo git clone https://github.com/SEU-USUARIO/orquestrador-leads.git $PROJECT_DIR && sudo chown -R \$USER:\$USER $PROJECT_DIR"
fi

cd $PROJECT_DIR

# Backend
log "🐍 Configurando backend Python..."
cd $PROJECT_DIR/backend
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pip install anthropic>=0.40.0

JWT_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")

cat > .env <<EOF
MONGO_URL=mongodb://localhost:27017
DB_NAME=orquestrador_prod
JWT_SECRET=$JWT_SECRET
ADMIN_EMAIL=$ADMIN_EMAIL
ADMIN_PASSWORD=$ADMIN_PASSWORD
FRONTEND_URL=https://$DOMAIN
ANTHROPIC_API_KEY=$ANTHROPIC_KEY
EOF

log "✅ Backend .env criado"

# Frontend
log "⚛️  Configurando frontend React..."
cd $PROJECT_DIR/frontend
yarn install

cat > .env <<EOF
REACT_APP_BACKEND_URL=https://$DOMAIN
EOF

log "🏗️  Buildando frontend (pode demorar 2-5min)..."
yarn build

# ============================================================
# Etapa 4: Supervisor (backend daemon)
# ============================================================
log "⚙️  Configurando supervisor..."
sudo tee /etc/supervisor/conf.d/orquestrador-backend.conf > /dev/null <<EOF
[program:orquestrador-backend]
directory=$PROJECT_DIR/backend
command=$PROJECT_DIR/backend/venv/bin/uvicorn server:app --host 0.0.0.0 --port 8001 --workers 2
user=$USER
autostart=true
autorestart=true
stderr_logfile=/var/log/orquestrador-backend.err.log
stdout_logfile=/var/log/orquestrador-backend.out.log
environment=PATH="$PROJECT_DIR/backend/venv/bin"
stopasgroup=true
killasgroup=true
EOF

sudo supervisorctl reread
sudo supervisorctl update
sudo supervisorctl start orquestrador-backend

# ============================================================
# Etapa 5: Nginx
# ============================================================
log "🌐 Configurando Nginx..."
sudo tee /etc/nginx/sites-available/orquestrador > /dev/null <<EOF
server {
    listen 80;
    server_name $DOMAIN;
    client_max_body_size 50M;
    
    location / {
        root $PROJECT_DIR/frontend/build;
        try_files \$uri \$uri/ /index.html;
        location ~* \.(js|css|png|jpg|jpeg|gif|ico|svg|woff|woff2)\$ {
            expires 1y;
            add_header Cache-Control "public, immutable";
        }
    }
    
    location /api {
        proxy_pass http://127.0.0.1:8001;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 90s;
    }
}
EOF

sudo ln -sf /etc/nginx/sites-available/orquestrador /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl restart nginx

# ============================================================
# Etapa 6: SSL com Let's Encrypt
# ============================================================
log "🔒 Instalando certbot para SSL..."
sudo apt install -y certbot python3-certbot-nginx
warn "Você precisa que o domínio $DOMAIN já esteja apontando para este servidor (registro A no DNS)"
read -p "DNS já configurado? Pressione ENTER para continuar com SSL ou Ctrl+C para pular: "
sudo certbot --nginx -d $DOMAIN --non-interactive --agree-tos -m $ADMIN_EMAIL --redirect || warn "SSL falhou - configure DNS e rode: sudo certbot --nginx -d $DOMAIN"

# ============================================================
# Etapa 7: Firewall
# ============================================================
log "🔥 Configurando firewall..."
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
echo "y" | sudo ufw enable

# ============================================================
# Etapa 8: Validação final
# ============================================================
log "✅ Validando serviços..."
sleep 3
sudo supervisorctl status orquestrador-backend
sudo systemctl is-active mongod || warn "MongoDB não está ativo"
sudo systemctl is-active nginx || warn "Nginx não está ativo"

cat <<EOF

============================================================
🎉 INSTALAÇÃO CONCLUÍDA!
============================================================

🌐 URL: https://$DOMAIN
👤 Admin: $ADMIN_EMAIL
🔑 Senha: (a que você forneceu)

📊 Comandos úteis:
  Ver logs:     sudo tail -f /var/log/orquestrador-backend.out.log
  Reiniciar:    sudo supervisorctl restart orquestrador-backend
  Status:       sudo supervisorctl status

📖 Documentação completa: DEPLOY.md

⚠️  IMPORTANTE: Se você está vindo da plataforma Emergent,
substitua emergentintegrations pelo SDK Anthropic em server.py
(veja seção "Migração de emergentintegrations" no DEPLOY.md)
EOF
