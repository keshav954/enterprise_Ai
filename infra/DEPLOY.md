# Enterprise AI Employee – Production Deployment Guide (Single Linux Server / AWS EC2)

This guide documents deploying the hardened **Enterprise AI Employee** application onto a single Linux host (e.g., AWS EC2) with Docker, Docker Compose, Nginx, and automated backups.

---

## 1. AWS EC2 Provisioning

### Recommended Server Specs
- **Instance Type:** `t3.small` (2 vCPU, 2 GB RAM) or `t3.medium` (2 vCPU, 4 GB RAM).
- **Architecture:** `x86_64` (or `t4g.small` ARM64).
- **Operating System:** Ubuntu 24.04 LTS.
- **Storage:** 30 GB gp3 SSD (root volume).

### Security Group Configuration
| Port | Protocol | Source | Purpose |
|---|---|---|---|
| 22 | TCP | Your Admin IP (`x.x.x.x/32`) | Secure SSH access |
| 80 | TCP | `0.0.0.0/0` | HTTP (Certbot SSL challenges & redirection) |
| 443 | TCP | `0.0.0.0/0` | HTTPS (Production web traffic) |

---

## 2. Server Initialization & Docker Setup

Connect to your EC2 instance:
```bash
ssh -i your-key.pem ubuntu@<your-ec2-ip>
```

Update system packages and install Docker:
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y curl git ufw fail2ban certbot python3-certbot-nginx

# Install official Docker repository and Engine
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh

# Allow non-root user to run Docker commands
sudo usermod -aG docker ubuntu
newgrp docker

# Verify Docker installation
docker --version
docker compose version
```

Configure UFW firewall:
```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

---

## 3. Clone Repository and Configure Environment

```bash
sudo mkdir -p /opt/enterprise-ai
sudo chown -R ubuntu:ubuntu /opt/enterprise-ai
cd /opt/enterprise-ai

# Clone the repository (checkout main once released, or your active release branch)
git clone https://github.com/keshav954/enterprise_Ai.git .
git checkout fix/go-live  # or 'main' after release merge

# Configure production environment variables
cp .env.example .env
nano .env
```

Ensure the following variables are configured in `.env`:
```ini
ENV=production
APP_API_KEY=your_generated_secret_key_here
GEMINI_API_KEY=your_google_ai_studio_api_key_here
GEMINI_MODEL=gemini-3.8-flash
GEMINI_FAKE=0
ALLOWED_ORIGINS=https://your-domain.com,https://www.your-domain.com
FORWARDED_ALLOW_IPS=172.16.0.0/12  # Docker bridge subnet for host Nginx proxy headers
RATE_LIMIT_PER_MIN=30
MAX_MESSAGE_CHARS=4000
MEMORY_DB_PATH=/app/data/memory.db
```

Generate secure application keys with:
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

---

## 4. Launching Application with Docker Compose

Ensure the persistent host volume directories exist and are writable by the non-root container user (`UID 10001`):
```bash
mkdir -p data workspace knowledge_base reports
sudo chown -R 10001:10001 data workspace knowledge_base reports
```

Build and launch the container in the background:
```bash
docker compose up -d --build
```

Verify container status and health:
```bash
docker compose ps
docker compose logs -f
```

Test internal health endpoint:
```bash
curl -i http://localhost:8000/health
```

Expected response (unauthenticated callers do not see `model`):
```json
{"status":"healthy","version":"0.5.0","gemini_configured":true,"gemini_fake":false,"auth_required":true}
```

---

## 5. Nginx Reverse Proxy & Turn on HTTPS

### Step A: Start with HTTP-Only (Local or Pre-SSL Testing)
Install Nginx and activate the site configuration:
```bash
sudo cp infra/nginx.conf /etc/nginx/sites-available/enterprise-ai
sudo ln -sf /etc/nginx/sites-available/enterprise-ai /etc/nginx/sites-enabled/enterprise-ai
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl restart nginx
```
By default, `set $redirect_to_https 0;` is active so HTTP on port `80` works immediately without SSL certificates.

### Step B: Turn on HTTPS (Step-by-Step for Production)
1. **Point your domain's DNS `A` record** (both `your-domain.com` and `www.your-domain.com`) to your server's public IPv4 address. Wait until `dig +short your-domain.com` returns your server IP.
2. **Allow ports 80 and 443** in your firewall (`sudo ufw allow 80/tcp; sudo ufw allow 443/tcp`) and cloud Security Group.
3. **Create a free Let's Encrypt certificate with Certbot:**
   ```bash
   sudo mkdir -p /var/www/certbot
   sudo apt install -y certbot python3-certbot-nginx
   sudo certbot certonly --webroot -w /var/www/certbot -d your-domain.com -d www.your-domain.com
   ```
   *(Or run `sudo certbot --nginx -d your-domain.com -d www.your-domain.com` to let Certbot edit the Nginx config automatically.)*
4. **Flip the HTTPS switch in `/etc/nginx/sites-available/enterprise-ai`:**
   - Change `set $redirect_to_https 0;` to `set $redirect_to_https 1;`.
   - Replace `your-domain.com` with your real domain name.
   - Remove the `# HTTPS_BLOCK: ` prefix from every line of the HTTPS server block at the bottom of `infra/nginx.conf`.
5. **Update `ALLOWED_ORIGINS` in `.env`** to `https://your-domain.com,https://www.your-domain.com` and restart the app container (`docker compose up -d`).
6. **Validate and reload Nginx:**
   ```bash
   sudo nginx -t
   sudo systemctl reload nginx
   ```
7. **Verify automatic certificate renewal:**
   ```bash
   sudo certbot renew --dry-run
   ```
   Certbot installs a systemd timer (`systemctl status certbot.timer`) that renews certificates automatically before expiry.

---

## 6. Backups and restore

### Creating Backups
Run the built-in hot backup utility (`scripts/backup_db.py`) to snapshot both the SQLite database (`memory.db`) and vector store (`data/vectors/`) into `data/backups/` (keeping the 7 most recent backups by default):

- **Docker Compose method (Recommended in production so `UID 10001` file permissions match):**
  ```bash
  docker compose exec -T app python scripts/backup_db.py --keep 7
  ```
- **Local Python / host method (when running without Docker):**
  ```bash
  python3 scripts/backup_db.py --keep 7
  ```

### Recommended Daily Schedule (2:00 AM UTC)
Add a daily cron job on the Linux host so backups run automatically every night:
```bash
(crontab -l 2>/dev/null; echo "0 2 * * * cd /opt/enterprise-ai && docker compose exec -T app python scripts/backup_db.py --keep 7 >> /var/log/enterprise-ai-backup.log 2>&1") | crontab -
```
*(Or if running directly on the host without Docker, replace `docker compose exec -T app python` with `/opt/enterprise-ai/.venv/bin/python`.)*

### Restoring from Backup (with `--dry-run` First)
1. **Verify the latest backup without modifying live files (`--dry-run`):**
   - Docker:
     ```bash
     docker compose exec -T app python scripts/restore_db.py --backup-dir data/backups --dry-run
     ```
   - Host Python:
     ```bash
     python3 scripts/restore_db.py --backup-dir data/backups --dry-run
     ```
2. **Stop the server cleanly, restore, and start again:**
   - Docker Compose:
     ```bash
     docker compose stop app
     docker compose run --rm --no-deps --entrypoint python app scripts/restore_db.py --backup-dir data/backups
     docker compose start app
     ```
   - Host Python:
     ```bash
     # Stop the running uvicorn/run.py server first, then run:
     python3 scripts/restore_db.py --backup-dir data/backups
     ```
   To restore a specific snapshot timestamp instead of the newest one, pass `--db-backup data/backups/memory_<timestamp>.db` and `--vectors-backup data/backups/vectors_<timestamp>.zip`.

---

## 7. Zero-Downtime Updates & Rollback Procedure

### Deploying Updates
```bash
cd /opt/enterprise-ai
git pull origin main
docker compose up -d --build
```

### Emergency Rollback
If an issue occurs after deployment:
```bash
cd /opt/enterprise-ai
git log --oneline -n 5
git checkout <previous-commit-hash>
docker compose up -d --build
```
Or follow the **Backups and restore** section above to roll back database and vector files.

