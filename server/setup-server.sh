#!/usr/bin/env bash
# Krypton VPN: настройка сервера (Ubuntu/Debian, запуск от root). Ставит Xray с VLESS + Reality.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Запустите от root"; exit 1; }
SNI="${SNI:-www.microsoft.com}"
CFG=/usr/local/etc/xray/config.json

apt-get update -qq && apt-get install -y -qq curl openssl >/dev/null
if ss -ltnp | grep ':443 ' | grep -vq xray; then echo "Порт 443 уже занят другой программой"; exit 1; fi
bash -c "$(curl -fsSL https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" @ install

UUID=$(xray uuid)
KEYS=$(xray x25519)
PRIVATE=$(echo "$KEYS" | awk -F': *' 'tolower($1) ~ /private/ {print $2; exit}')
PUBLIC=$(echo "$KEYS" | awk -F': *' 'tolower($1) ~ /public/ {print $2; exit}')
SID=$(openssl rand -hex 8)
[ -n "$PRIVATE" ] && [ -n "$PUBLIC" ] || { echo "Не удалось получить ключи"; exit 1; }

[ -f "$CFG" ] && cp "$CFG" "$CFG.bak.$(date +%s)"
cat > "$CFG" <<JSON
{"log":{"loglevel":"warning"},
 "inbounds":[{"listen":"0.0.0.0","port":443,"protocol":"vless",
   "settings":{"clients":[{"id":"$UUID","flow":"xtls-rprx-vision"}],"decryption":"none"},
   "streamSettings":{"network":"tcp","security":"reality","realitySettings":{
     "target":"$SNI:443","serverNames":["$SNI"],"privateKey":"$PRIVATE","shortIds":["$SID"]}}}],
 "outbounds":[{"protocol":"freedom"}]}
JSON
chmod 644 "$CFG"
xray run -test -config "$CFG"
command -v ufw >/dev/null && ufw allow 443/tcp >/dev/null || true
systemctl enable -q xray && systemctl restart xray
sleep 2 && systemctl is-active -q xray || { journalctl -u xray -n 20; exit 1; }

IP=$(curl -4 -fsS https://api.ipify.org)
echo
echo "Готово. Ваша ссылка (никому не показывайте):"
echo "vless://$UUID@$IP:443?type=tcp&security=reality&flow=xtls-rprx-vision&sni=$SNI&fp=chrome&pbk=$PUBLIC&sid=$SID#Krypton"
