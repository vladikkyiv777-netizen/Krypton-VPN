#!/usr/bin/env bash
# Krypton: личные ключи на VPN-сервере. Сначала setup-server.sh и/или setup-proxy.sh.
# PANEL=https://адрес:8443 NODE_KEY=ключ HOST=адрес_из_ссылки bash setup-node.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Запустите от root"; exit 1; }
: "${PANEL:?Укажите PANEL}" "${NODE_KEY:?Укажите NODE_KEY}"
HOST="${HOST:-$(curl -4 -fsS https://api.ipify.org)}"
RAW=https://raw.githubusercontent.com/vladikkyiv777-netizen/Krypton-VPN/main/server
apt-get update -qq && apt-get install -y -qq curl python3 >/dev/null
install -d -m 755 /opt/krypton
curl -fsSL "$RAW/sync.py" -o /opt/krypton/sync.py
( umask 077; printf 'PANEL=%s\nNODE_KEY=%s\nHOST=%s\n' "$PANEL" "$NODE_KEY" "$HOST" > /etc/krypton-node.env )
cat > /etc/systemd/system/krypton-sync.service <<UNIT
[Unit]
Description=Krypton key sync
[Service]
Type=oneshot
EnvironmentFile=/etc/krypton-node.env
ExecStart=/usr/bin/python3 -I /opt/krypton/sync.py
UNIT
cat > /etc/systemd/system/krypton-sync.timer <<UNIT
[Unit]
Description=Krypton key sync every minute
[Timer]
OnBootSec=30
OnUnitActiveSec=60
AccuracySec=5
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable -q --now krypton-sync.timer
systemctl start krypton-sync.service || { journalctl -u krypton-sync -n 20 --no-pager; exit 1; }
echo "Готово. В админке у серверов с адресом $HOST должна стоять галочка «личные ключи»."
