#!/usr/bin/env bash
# Krypton + vpn-admin v2: vpn-admin становится главной панелью (серверы и пользователи).
# Запускать от root на сервере админки, после setup-admin.sh.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Запустите от root"; exit 1; }
[ -s /etc/krypton.env ] && [ -d /etc/caddy/conf.d ] || { echo "Сначала запустите свежий setup-admin.sh"; exit 1; }
PORT="${PORT:-8445}"
REPO=vladikkyiv777-netizen/Krypton-VPN
case "$(uname -m)" in x86_64) ARCH=amd64 ;; aarch64) ARCH=arm64 ;; *) echo "Неизвестный процессор"; exit 1 ;; esac
IP=$(curl -4 -fsS https://api.ipify.org)
DOMAIN="${DOMAIN:-${IP//./-}.sslip.io}"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT

# 1. vpn-admin из официального релиза
URL=$(curl -fsSL https://api.github.com/repos/ks-tool/vpn-admin/releases/latest |
  grep -o "https://[^\"]*/vpn-admin_[^\"/]*_linux_$ARCH\.tar\.gz" | head -1)
[ -n "$URL" ] || { echo "Не найден релиз vpn-admin для linux $ARCH"; exit 1; }
curl -fsSL "$URL" -o "$TMP/admin.tgz"
tar -xzf "$TMP/admin.tgz" -C "$TMP" vpn-admin
install -m 755 "$TMP/vpn-admin" /usr/local/bin/vpn-admin

# 2. Модуль Xray с Reality (собирается в репозитории Krypton)
install -d -m 755 /opt/vpn-providers
curl -fsSL "https://github.com/$REPO/releases/download/vpn-provider-xray/vpn-provider-xray-linux-$ARCH" -o /opt/vpn-providers/vpn-provider-xray
chmod 755 /opt/vpn-providers/vpn-provider-xray

id vpnadmin >/dev/null 2>&1 || useradd --system --create-home --home-dir /var/lib/vpn-admin --shell /usr/sbin/nologin vpnadmin
chmod 700 /var/lib/vpn-admin
cat > /etc/systemd/system/vpn-admin.service <<UNIT
[Unit]
Description=vpn-admin
After=network.target

[Service]
User=vpnadmin
Environment=HOME=/var/lib/vpn-admin VPN_ADMIN_ADDR=127.0.0.1:8081
WorkingDirectory=/var/lib/vpn-admin
ExecStart=/usr/local/bin/vpn-admin
Restart=always

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable -q vpn-admin
systemctl restart vpn-admin
for _ in $(seq 30); do curl -s -o /dev/null http://127.0.0.1:8081/ && break; sleep 1; done

# 3. Пароль admin/admin меняется до того, как панель станет доступна из интернета
if ! grep -q ^VPN_ADMIN_PASSWORD= /etc/krypton.env; then
  NEW=$(openssl rand -hex 16)
  JAR="$TMP/cookie"
  curl -fsS -c "$JAR" -H 'Content-Type: application/json' -d '{"username":"admin","password":"admin"}' http://127.0.0.1:8081/auth/login ||
    { echo "Не удалось войти с паролем по умолчанию. Впишите VPN_ADMIN_PASSWORD=ваш_пароль в /etc/krypton.env и запустите снова."; exit 1; }
  printf '{"currentPassword":"admin","newPassword":"%s"}' "$NEW" |
    curl -fsS -b "$JAR" -H 'Content-Type: application/json' -d @- http://127.0.0.1:8081/auth/change-credentials
  echo "VPN_ADMIN_PASSWORD=$NEW" >> /etc/krypton.env
fi
grep -q ^VPN_ADMIN_URL= /etc/krypton.env || echo "VPN_ADMIN_URL=http://127.0.0.1:8081" >> /etc/krypton.env

cat > /etc/caddy/conf.d/vpn-admin.caddy <<CADDY
https://$DOMAIN:$PORT {
	tls {
		issuer acme {
			disable_tlsalpn_challenge
		}
	}
	reverse_proxy 127.0.0.1:8081
}
CADDY
command -v ufw >/dev/null && ufw allow "$PORT"/tcp >/dev/null || true
systemctl restart caddy krypton
printf '\nГотово.\nГлавная панель: https://%s:%s\nЛогин: admin\nПароль: %s\nМодуль Xray (указать при установке провайдера): /opt/vpn-providers/vpn-provider-xray\n' \
  "$DOMAIN" "$PORT" "$(sed -n 's/^VPN_ADMIN_PASSWORD=//p' /etc/krypton.env)"
