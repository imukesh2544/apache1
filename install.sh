#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# StratEdge Pro — Install & Launch Script
# Usage: bash install.sh [--reset] [--dev]
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

RESET=false
DEV=false
for arg in "$@"; do
  case $arg in
    --reset) RESET=true ;;
    --dev)   DEV=true   ;;
  esac
done

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; BOLD='\033[1m'; RESET_COLOR='\033[0m'

banner() {
  echo -e "${CYAN}${BOLD}"
  echo "  ╔═══════════════════════════════════════╗"
  echo "  ║     ⚡  StratEdge Pro v1.0.0          ║"
  echo "  ║  Institutional Trading Research        ║"
  echo "  ║  & Backtesting Platform                ║"
  echo "  ╚═══════════════════════════════════════╝"
  echo -e "${RESET_COLOR}"
}

info()    { echo -e "${GREEN}[✓]${RESET_COLOR} $1"; }
warn()    { echo -e "${YELLOW}[!]${RESET_COLOR} $1"; }
error()   { echo -e "${RED}[✗]${RESET_COLOR} $1"; exit 1; }
step()    { echo -e "\n${BOLD}${CYAN}── $1${RESET_COLOR}"; }

banner

# ── Prerequisites ─────────────────────────────────────────────────────────────
step "Checking prerequisites"

command -v docker   >/dev/null 2>&1 || error "Docker not found. Install from https://docs.docker.com/get-docker/"
command -v docker   >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 || \
  error "Docker Compose not found. Install from https://docs.docker.com/compose/install/"

info "Docker $(docker --version | cut -d' ' -f3 | tr -d ',')"
info "Docker Compose $(docker compose version --short)"

# ── Optional: Node.js check for local dev ─────────────────────────────────────
if $DEV; then
  command -v node >/dev/null 2>&1 || warn "Node.js not found — frontend will run in Docker only"
  command -v python3 >/dev/null 2>&1 && info "Python $(python3 --version)"
fi

# ── Reset ─────────────────────────────────────────────────────────────────────
if $RESET; then
  step "Resetting all data (--reset flag)"
  warn "This will delete all databases, strategies, and backtest results!"
  read -p "  Are you sure? (y/N): " confirm
  if [[ "$confirm" =~ ^[Yy]$ ]]; then
    docker compose down -v --remove-orphans 2>/dev/null || true
    info "Volumes cleared"
  else
    info "Reset cancelled"
  fi
fi

# ── Environment ───────────────────────────────────────────────────────────────
step "Setting up environment"

if [ ! -f .env ]; then
  cat > .env << 'EOF'
# StratEdge Pro Environment
ENVIRONMENT=development
SECRET_KEY=change-me-in-production-use-openssl-rand-hex-32
DATABASE_URL=postgresql+asyncpg://stratedge:stratedge_secret@postgres:5432/stratedge
REDIS_URL=redis://redis:6379/0
CELERY_BROKER_URL=redis://redis:6379/1
CELERY_RESULT_BACKEND=redis://redis:6379/2
DATA_DIR=/app/data
PARQUET_DIR=/app/data/parquet
REPORTS_DIR=/app/data/reports
EOF
  info "Created .env file"
else
  info ".env already exists"
fi

# ── Build & Launch ────────────────────────────────────────────────────────────
step "Building Docker images (first run takes 3-5 minutes)"
docker compose build --parallel

step "Starting all services"
docker compose up -d

# ── Health check ──────────────────────────────────────────────────────────────
step "Waiting for services to be healthy"

wait_for() {
  local service=$1
  local url=$2
  local retries=30
  local i=0
  while [ $i -lt $retries ]; do
    if curl -sf "$url" >/dev/null 2>&1; then
      info "$service is ready"
      return 0
    fi
    sleep 2
    ((i++))
    echo -n "."
  done
  warn "$service did not respond after ${retries} attempts"
}

echo -n "  Waiting for API"
wait_for "Backend API"  "http://localhost:8000/health"
echo -n "  Waiting for Frontend"
wait_for "Frontend"     "http://localhost:3000"

# ── Summary ───────────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}${BOLD}═══════════════════════════════════════════════${RESET_COLOR}"
echo -e "${GREEN}${BOLD}  ✅  StratEdge Pro is running!                ${RESET_COLOR}"
echo -e "${GREEN}${BOLD}═══════════════════════════════════════════════${RESET_COLOR}"
echo ""
echo -e "  📊 Platform:    ${CYAN}http://localhost:3000${RESET_COLOR}"
echo -e "  🔌 API Docs:    ${CYAN}http://localhost:8000/api/docs${RESET_COLOR}"
echo -e "  🌺 Task Queue:  ${CYAN}http://localhost:5555${RESET_COLOR}   (Flower)"
echo ""
echo -e "  Quick commands:"
echo -e "    ${YELLOW}docker compose logs -f backend${RESET_COLOR}   # API logs"
echo -e "    ${YELLOW}docker compose logs -f worker${RESET_COLOR}    # Worker logs"
echo -e "    ${YELLOW}docker compose down${RESET_COLOR}              # Stop everything"
echo -e "    ${YELLOW}bash install.sh --reset${RESET_COLOR}         # Full reset"
echo ""
