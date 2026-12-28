# Свой сервер за 4 шага (VPS с Ubuntu, домен для админки)

**Админка одной командой** (домен не нужен):

    curl -fsSLO https://raw.githubusercontent.com/vladikkyiv777-netizen/Krypton-VPN/main/server/setup-admin.sh && bash setup-admin.sh

Ниже то же самое вручную.

## 1. Xray с VLESS + Reality
    bash -c "$(curl -L https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" @ install
    xray uuid            # UUID клиента
    xray x25519          # приватный и публичный (Password) ключи
    openssl rand -hex 8  # shortId

`/usr/local/etc/xray/config.json` (подставьте свои значения):

    {"inbounds":[{"listen":"0.0.0.0","port":443,"protocol":"vless",
      "settings":{"clients":[{"id":"UUID","flow":"xtls-rprx-vision"}],"decryption":"none"},
      "streamSettings":{"network":"tcp","security":"reality","realitySettings":{
        "target":"www.example.com:443","serverNames":["www.example.com"],
        "privateKey":"ПРИВАТНЫЙ","shortIds":["SHORTID"]}}}],
     "outbounds":[{"protocol":"freedom"}]}

    systemctl restart xray

Ссылка для админки:

    vless://UUID@IP_СЕРВЕРА:443?type=tcp&security=reality&flow=xtls-rprx-vision&sni=www.example.com&fp=chrome&pbk=ПУБЛИЧНЫЙ&sid=SHORTID

## 2. Админка
Порт 443 занят Xray, поэтому админку лучше держать на другом VPS (или открыть на порту 8443).

    ADMIN_PASSWORD='длинный-пароль' DB_FILE=/var/lib/kokon.json python3 server.py

## 3. HTTPS
Установите Caddy, `/etc/caddy/Caddyfile`:

    vpn.ваш-домен.com {
        reverse_proxy 127.0.0.1:8080
    }

Админка: `https://vpn.ваш-домен.com/admin`, логин `admin`.

## 4. Приложение
Впишите `https://vpn.ваш-домен.com/api/servers` в `API_URLS` в `app/build.gradle.kts` и соберите APK.

## Белые списки
Если мобильный интернет пропускает только разрешённые адреса, ни один протокол сам это не обходит.
Подключение пройдёт, только если IP вашего сервера (и SNI) входит в разрешённые у этого оператора.
Добавьте в админке несколько серверов у разных провайдеров: приложение переберёт их по очереди.

## Безопасность
Список `/api/servers` открыт: кто знает адрес, увидит ссылки, включая Plus. Для платной службы
нужны проверка покупки на сервере и отдельный UUID каждому пользователю.

## Аккаунты пользователей

Приложение регистрирует пользователей через `/api/register` и `/api/login`. Нужны домен и HTTPS,
в приложении: Настройки → «Адрес админки». Аккаунты хранятся в `users.json` (путь задаётся
переменной `USERS_FILE`), пароли только в виде scrypt-хэша. Plus выдаётся в админке, раздел «Пользователи».
Восстановления пароля и подтверждения почты нет.

## Личные ключи

Без этого все получают одну и ту же ссылку. Чтобы у каждого был свой ключ и его можно было отключить:

1. На VPN-сервере выполните команду с `setup-node.sh`, которую в конце печатает `setup-admin.sh`.
2. Добавьте сервер в админке с галочкой «личные ключи».

Такие серверы видят только вошедшие в аккаунт. Блокировка и Plus доходят до сервера примерно за минуту.
Когда список пользователей меняется, Xray перезапускается и соединения кратко обрываются.

## Что есть в админке

- Серверы: добавление, изменение, скрытие, проверка порта, нагрузка и состояние Xray (нужен `setup-node.sh`).
- Пользователи: создание, Plus навсегда или на срок, смена пароля, блокировка, лимит устройств, выход со всех устройств.
- Вход с кодом (2FA), журнал действий, резервная копия.

Если потерян телефон с кодами: `rm /var/lib/krypton/totp.key` на сервере.

Обновление: запустите заново `setup-admin.sh` на сервере админки и `setup-node.sh` на VPN-серверах. Данные сохраняются.
