#!/usr/bin/env bash
# Krypton: HTTPS-прокси для расширения Chrome. Добавляет вход в Xray, не трогая остальные.
# Запуск от root:  DOMAIN=proxy.ваш-домен.com EMAIL=вы@почта bash setup-proxy.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Запустите от root"; exit 1; }
: "${DOMAIN:?Укажите DOMAIN (домен должен указывать на этот сервер)}" "${EMAIL:?Укажите EMAIL}"
PORT="${PORT:-8444}"
CFG=/usr/local/etc/xray/config.json
CERTS=/usr/local/etc/xray/certs

apt-get update -qq && apt-get install -y -qq curl openssl certbot python3 >/dev/null
command -v xray >/dev/null || bash -c "$(curl -fsSL https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" @ install
command -v ufw >/dev/null && { ufw allow 80/tcp >/dev/null; ufw allow "$PORT"/tcp >/dev/null; } || true
# Если админка (Caddy) занимает порт 80, она останавливается только на время выпуска и продления.
HOOKS=()
systemctl is-active -q caddy && HOOKS=(--pre-hook "systemctl stop caddy" --post-hook "systemctl start caddy")
certbot certonly --standalone -n --agree-tos -m "$EMAIL" -d "$DOMAIN" "${HOOKS[@]}"

# Копия сертификата для Xray, обновляется после каждого продления.
HOOK=/etc/letsencrypt/renewal-hooks/deploy/krypton.sh
mkdir -p "$(dirname "$HOOK")"
cat > "$HOOK" <<HOOKEND
#!/bin/sh
install -d -m 750 -o root -g nogroup $CERTS
install -m 640 -o root -g nogroup /etc/letsencrypt/live/$DOMAIN/fullchain.pem $CERTS/fullchain.pem
install -m 640 -o root -g nogroup /etc/letsencrypt/live/$DOMAIN/privkey.pem $CERTS/privkey.pem
systemctl restart xray
HOOKEND
chmod 755 "$HOOK"
"$HOOK"

PASSWORD=$(openssl rand -hex 16)
[ -s "$CFG" ] && cp "$CFG" "$CFG.bak.$(date +%s)"
PORT="$PORT" PASSWORD="$PASSWORD" CFG="$CFG" CERTS="$CERTS" python3 -I - <<'PY'
import json, os
path, certs = os.environ["CFG"], os.environ["CERTS"]
try:
    cfg = json.load(open(path)) or {}
except FileNotFoundError:
    cfg = {}
inbounds = [i for i in cfg.get("inbounds", []) if i.get("tag") != "krypton-chrome"]
inbounds.append({"tag": "krypton-chrome", "listen": "0.0.0.0", "port": int(os.environ["PORT"]), "protocol": "http",
    "settings": {"accounts": [{"user": "krypton", "pass": os.environ["PASSWORD"]}]},
    "streamSettings": {"network": "tcp", "security": "tls", "tlsSettings": {"alpn": ["http/1.1"],
        "certificates": [{"certificateFile": certs + "/fullchain.pem", "keyFile": certs + "/privkey.pem"}]}}})
cfg["inbounds"] = inbounds
cfg.setdefault("outbounds", [{"protocol": "freedom"}])
json.dump(cfg, open(path, "w"), indent=1)
PY
xray run -test -config "$CFG"
systemctl enable -q xray && systemctl restart xray
sleep 2 && systemctl is-active -q xray || { journalctl -u xray -n 20; exit 1; }
printf '\nГотово. Впишите в расширение (никому не показывайте):\nДомен: %s\nПорт: %s\nЛогин: krypton\nПароль: %s\n' "$DOMAIN" "$PORT" "$PASSWORD"
printf 'Ссылка для админки: https://krypton:%s@%s:%s\n' "$PASSWORD" "$DOMAIN" "$PORT"
