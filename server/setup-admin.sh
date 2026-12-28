#!/usr/bin/env bash
# Krypton: админка одной командой (Ubuntu 24.04 / Debian 12, запуск от root).
# Домен не обязателен: без DOMAIN используется бесплатное имя вида 1-2-3-4.sslip.io.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Запустите от root"; exit 1; }
PORT="${PORT:-8443}"
RAW=https://raw.githubusercontent.com/vladikkyiv777-netizen/Krypton-VPN/main/server

apt-get update -qq && apt-get install -y -qq curl openssl python3 caddy >/dev/null
if ss -ltnp | grep ':80 ' | grep -vq caddy; then echo "Порт 80 занят другой программой, он нужен для сертификата"; exit 1; fi
IP=$(curl -4 -fsS https://api.ipify.org)
DOMAIN="${DOMAIN:-${IP//./-}.sslip.io}"

id krypton >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin krypton
install -d -m 755 /opt/krypton
install -d -m 700 -o krypton -g krypton /var/lib/krypton
curl -fsSL "$RAW/server.py" -o /opt/krypton/server.py
curl -fsSL "$RAW/bridge.py" -o /opt/krypton/bridge.py
chmod 644 /opt/krypton/server.py /opt/krypton/bridge.py
# Пароль создаётся один раз и переживает повторный запуск (так обновляется админка).
[ -s /etc/krypton.env ] || (umask 077; echo "ADMIN_PASSWORD=$(openssl rand -hex 12)" > /etc/krypton.env)

grep -q ^NODE_KEY= /etc/krypton.env || echo "NODE_KEY=$(openssl rand -hex 24)" >> /etc/krypton.env

cat > /etc/systemd/system/krypton.service <<UNIT
[Unit]
Description=Krypton admin panel
After=network.target

[Service]
User=krypton
EnvironmentFile=/etc/krypton.env
Environment=DB_FILE=/var/lib/krypton/servers.json USERS_FILE=/var/lib/krypton/users.json PORT=8080
ExecStart=/usr/bin/python3 -I /opt/krypton/server.py
Restart=always

[Install]
WantedBy=multi-user.target
UNIT

# Порт 443 может занимать Xray, поэтому HTTPS на 8443, а сертификат проверяется через порт 80.
[ -s /etc/caddy/Caddyfile ] && cp /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.bak.$(date +%s)"
install -d -m 755 /etc/caddy/conf.d
cat > /etc/caddy/Caddyfile <<CADDY
import /etc/caddy/conf.d/*.caddy

https://$DOMAIN:$PORT {
	tls {
		issuer acme {
			disable_tlsalpn_challenge
		}
	}
	reverse_proxy 127.0.0.1:8080
}
CADDY
command -v ufw >/dev/null && { ufw allow 80/tcp >/dev/null; ufw allow "$PORT"/tcp >/dev/null; } || true
systemctl daemon-reload
systemctl enable -q krypton caddy
systemctl restart krypton caddy
for _ in $(seq 30); do curl -fsS "https://$DOMAIN:$PORT/api/servers" >/dev/null 2>&1 && break; sleep 2; done
curl -fsS "https://$DOMAIN:$PORT/api/servers" >/dev/null || { echo "Админка не отвечает по HTTPS:"; journalctl -u krypton -u caddy -n 20 --no-pager; exit 1; }
printf '\nГотово.\nАдминка: https://%s:%s/admin\nЛогин: admin\nПароль: %s\nАдрес для приложения: https://%s:%s\n' \
  "$DOMAIN" "$PORT" "$(sed -n 's/^ADMIN_PASSWORD=//p' /etc/krypton.env)" "$DOMAIN" "$PORT"
printf '\nЛичные ключи: на каждом VPN-сервере выполните (никому не показывайте):\ncurl -fsSLO %s/setup-node.sh && PANEL=https://%s:%s NODE_KEY=%s bash setup-node.sh\n' \
  "$RAW" "$DOMAIN" "$PORT" "$(sed -n 's/^NODE_KEY=//p' /etc/krypton.env)"
