#!/usr/bin/env python3
"""Админка и список серверов Krypton. Только стандартная библиотека.
Запуск: ADMIN_PASSWORD='длинный-пароль' python3 server.py  (слушает 127.0.0.1:8080, HTTPS даёт Caddy)"""
import base64, calendar, hashlib, hmac, html, json, os, re, secrets, socket, subprocess, sys, tempfile, threading, time, uuid
import urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, parse_qs, urlencode, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # запуск с -I не добавляет папку скрипта
import bridge

PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
DB = os.environ.get("DB_FILE", "servers.json")
CSRF = secrets.token_urlsafe(32)
LOCK = threading.Lock()
USERS = os.environ.get("USERS_FILE", "users.json")
NODE_KEY = os.environ.get("NODE_KEY", "")  # ключ, по которому VPN-серверы берут список пользователей
HITS = {}  # попытки входа по адресам
SESSIONS = {}  # вход в админку: ключ cookie -> срок действия
DATA = os.path.dirname(os.path.abspath(USERS))
AUDIT = os.path.join(DATA, "audit.log")
TOTP = os.path.join(DATA, "totp.key")  # если файл удалить на сервере, 2FA выключится
PENDING = {}  # 2FA, ещё не подтверждённая кодом
NODES = {}  # адрес VPN-сервера -> последний отчёт агента
PLAY_KEY = os.path.join(DATA, "play.json")  # ключ сервисного аккаунта Google, вставляется в админке
PACKAGE, PRODUCT = "com.kryptonvpn.app", "krypton_plus"
ACCESS = {}  # временный токен Google

def google(url, data=None, headers={}):
    """Запрос к Google. Возвращает разобранный JSON."""
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=15) as reply:
        body = reply.read()
    return json.loads(body) if body else {}

def play_key():
    try:
        with open(PLAY_KEY, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None

def access_token(key):
    """Вход сервисного аккаунта: подписанный JWT обменивается на токен на один час."""
    now = int(time.time())
    if ACCESS.get("email") == key["client_email"] and ACCESS["until"] > now + 60:
        return ACCESS["token"]
    part = lambda v: base64.urlsafe_b64encode(v if isinstance(v, bytes) else json.dumps(v).encode()).rstrip(b"=")
    text = part({"alg": "RS256", "typ": "JWT"}) + b"." + part({
        "iss": key["client_email"], "scope": "https://www.googleapis.com/auth/androidpublisher",
        "aud": "https://oauth2.googleapis.com/token", "iat": now, "exp": now + 3600})
    with tempfile.NamedTemporaryFile("w", dir=DATA) as pem:  # права 0600, удаляется сразу
        pem.write(key["private_key"])
        pem.flush()
        sign = subprocess.run(["openssl", "dgst", "-sha256", "-sign", pem.name], input=text,
                              capture_output=True, check=True).stdout
    form = urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                      "assertion": (text + b"." + part(sign)).decode()}).encode()
    reply = google("https://oauth2.googleapis.com/token", form)
    ACCESS.update(email=key["client_email"], token=reply["access_token"], until=now + 3600)
    return ACCESS["token"]

def check_purchase(purchase):
    """Спрашивает Google о покупке: (до какого времени оплачено, старый токен). 0 = доступа нет."""
    auth = {"Authorization": "Bearer " + access_token(play_key())}
    app = f"https://androidpublisher.googleapis.com/androidpublisher/v3/applications/{PACKAGE}/purchases"
    info = google(f"{app}/subscriptionsv2/tokens/{quote(purchase, safe='')}", headers=auth)
    until = 0
    # отменённая подписка действует до конца оплаченного срока
    if info.get("subscriptionState") in ("SUBSCRIPTION_STATE_ACTIVE", "SUBSCRIPTION_STATE_IN_GRACE_PERIOD",
                                         "SUBSCRIPTION_STATE_CANCELED"):
        for item in info.get("lineItems", []):
            if item.get("productId") == PRODUCT and item.get("expiryTime"):
                until = max(until, calendar.timegm(time.strptime(item["expiryTime"][:19], "%Y-%m-%dT%H:%M:%S")))
    if until and info.get("acknowledgementState") == "ACKNOWLEDGEMENT_STATE_PENDING":
        # без подтверждения в течение трёх дней Google возвращает деньги
        google(f"{app}/subscriptions/{PRODUCT}/tokens/{quote(purchase, safe='')}:acknowledge", b"{}",
               auth | {"Content-Type": "application/json"})
    return until, info.get("linkedPurchaseToken", "")

def is_plus(user):
    """Plus выдан вручную или оплачен в Google Play (час запаса на продление)."""
    return bool(user["plus"] or user.get("play", {}).get("until", 0) > time.time() - 3600)

BRIDGE = bridge.Bridge(os.path.join(DATA, "vpnadmin.json"), lambda: load_users(), is_plus)

def claim(email, purchase):
    """Привязывает покупку к аккаунту. Возвращает (код, ответ)."""
    if not re.fullmatch(r"[A-Za-z0-9._~-]{10,2000}", purchase):
        return 400, {"error": "Неверный запрос"}
    if not play_key():
        return 503, {"error": "Google Play ещё не настроен в админке"}
    taken = {"error": "Эта подписка уже привязана к другому аккаунту"}
    if any(m != email and u.get("play", {}).get("token") == purchase for m, u in load_users().items()):
        return 409, taken
    try:
        until, old = check_purchase(purchase)
    except (urllib.error.URLError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print("Google Play:", error)
        return 502, {"error": "Не удалось проверить покупку, повторим позже"}
    with LOCK:
        users = load_users()
        if email not in users:
            return 401, {"error": "Войдите заново"}
        for mail, other in users.items():
            token = other.get("play", {}).get("token")
            if mail != email and token == purchase:
                return 409, taken
            if old and token == old:  # подписку заменили новой
                del other["play"]
        if until:
            users[email]["play"] = {"token": purchase, "until": until, "last": until, "checked": time.time()}
            save_users(users)
    return 200, {"plus": is_plus(users[email])}

def recheck():
    """Продления, отмены и возвраты: раз в 6 часов и около конца срока."""
    now = time.time()
    for email, user in load_users().items():
        play = user.get("play")
        if not play or not play_key() or now - play["last"] > 60 * 86400:  # токен живёт 60 дней после срока
            continue
        if now - play["checked"] < (600 if play["until"] - now < 3600 else 6 * 3600):
            continue
        try:
            until = check_purchase(play["token"])[0]
        except Exception as error:  # сеть или Google: оставляем прежний срок
            print("Google Play:", error)
            continue
        with LOCK:
            users = load_users()
            current = users.get(email, {}).get("play")
            if current and current["token"] == play["token"]:
                current.update(until=until, last=until or current["last"], checked=now)
                save_users(users)

def rechecker():
    while True:
        try:
            recheck()
        except Exception as error:
            print("Google Play:", error)
        time.sleep(600)

def load():
    try:
        with open(DB, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []

def save(rows):
    tmp = DB + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DB)

def load_users():
    try:
        with open(USERS, encoding="utf-8") as f:
            users = json.load(f)
    except FileNotFoundError:
        return {}
    today = time.strftime("%Y-%m-%d")
    for user in users.values():
        if user.get("plus_until") and user["plus_until"] < today:  # срок Plus истёк
            user["plus"], user["plus_until"] = False, ""
    return users

def audit(text):
    with open(os.open(AUDIT, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
        f.write(time.strftime("%d.%m.%Y %H:%M ") + " ".join(text.split())[:200] + "\n")

def history():
    try:
        with open(AUDIT, encoding="utf-8") as f:
            return f.read().splitlines()[-50:][::-1]
    except FileNotFoundError:
        return []

def totp(secret, step):
    """Код из приложения-аутентификатора (RFC 6238)."""
    digest_ = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    at = digest_[-1] & 15
    return f"{(int.from_bytes(digest_[at:at + 4], 'big') & 0x7fffffff) % 1000000:06d}"

def code_ok(secret, code):
    now = int(time.time()) // 30
    return any(hmac.compare_digest(totp(secret, now + d).encode(), code.encode()) for d in (-1, 0, 1))

def totp_secret():
    try:
        with open(TOTP) as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""

def save_users(users):
    tmp = USERS + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(users, f, ensure_ascii=False)
    os.replace(tmp, USERS)

def digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def find_user(token):
    """Возвращает (почта, пользователь) по токену входа или (None, None)."""
    if token:
        hashed = token_hash(token)
        for email, user in load_users().items():
            if any(hmac.compare_digest(t, hashed) for t in user.get("tokens", [])):
                return email, user
    return None, None

def visible(scheme, token):
    """Серверы для пользователя. В личных вместо общего ключа подставляется ключ аккаунта."""
    email, user = find_user(token)
    if user and user.get("blocked"):
        user = None
    out = []
    for r in load():
        if not r["on"] or not r["link"].startswith(scheme):
            continue
        link = r["link"]
        if r.get("personal"):
            if not user or (r["plus"] and not is_plus(user)):
                continue
            u = urlsplit(link)
            key = user["uuid"] if u.scheme == "vless" else user["uuid"][:8] + ":" + user["uuid"]
            link = u._replace(netloc=quote(key, safe=":") + "@" + u.netloc.rsplit("@", 1)[1]).geturl()
        out.append({k: r[k] for k in ("id", "country", "name", "plus")}
                   | {"link": link, "p2p": r.get("p2p", False), "tor": r.get("tor", False)})
    if user and scheme == "vless://":
        out += BRIDGE.rows(email, user)  # серверы из vpn-admin
    return out

def node_users(host):
    """Кого пускать на VPN-сервер с этим адресом. Только Plus, если все его записи Plus."""
    rows = [r for r in load() if r["on"] and r.get("personal") and urlsplit(r["link"]).hostname == host]
    if not rows:
        return []
    plus_only = all(r["plus"] for r in rows)
    return [u["uuid"] for u in load_users().values()
            if "uuid" in u and not u.get("blocked") and (is_plus(u) or not plus_only)]

def account(action, email, password):
    """Возвращает (код, ответ). Пароли хранятся только в виде scrypt-хэша."""
    email = email.strip().lower()
    if not (3 <= len(email) <= 120 and "@" in email[1:-1]):
        return 400, {"error": "Неверный адрес почты"}
    if not 8 <= len(password) <= 128:
        return 400, {"error": "Пароль: от 8 символов"}
    with LOCK:
        users = load_users()
        user = users.get(email)
        if action == "register":
            if user:
                return 409, {"error": "Такой аккаунт уже есть"}
            salt = secrets.token_hex(16)
            user = users[email] = {"salt": salt, "hash": digest(password, salt), "plus": False,
                                   "created": time.strftime("%d.%m.%Y")}
        elif not user or not hmac.compare_digest(user["hash"], digest(password, user["salt"])):
            return 401, {"error": "Неверная почта или пароль"}
        token = secrets.token_urlsafe(32)
        user.setdefault("uuid", str(uuid.uuid4()))
        # лишние устройства выходят из аккаунта, начиная с самого старого
        user["tokens"] = (user.get("tokens", []) + [token_hash(token)])[-user.get("devices", 5):]
        save_users(users)
    return 200, {"token": token, "email": email, "plus": is_plus(user)}

def check(country, name, link):
    if not (len(country) == 2 and country.isascii() and country.isalpha()):
        return "Код страны: две латинские буквы, например NL"
    if not name or len(name) > 60:
        return "Название: от 1 до 60 символов"
    try:
        u = urlsplit(link)
        ok = u.username and u.hostname and u.port and (u.scheme == "vless" or u.scheme == "https" and u.password)
    except ValueError:
        ok = False
    return "" if ok else "Нужна ссылка vless://UUID@адрес:порт?... или https://логин:пароль@домен:порт (для Chrome)"

MESSAGES = {"added": "Сервер добавлен", "saved": "Изменения сохранены", "deleted": "Удалено", "toggled": "Готово",
            "user": "Пользователь создан", "play": "Ключ Google принят", "2fa": "Вход с кодом включён", "no2fa": "Вход с кодом выключен", "password": "Пароль изменён, пользователю нужно войти заново",
            "short": "Пароль: от 8 до 128 символов"}

def shell(body):
    return f"""<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Krypton: админка</title><style>
body{{font:15px system-ui;background:#070a1a;color:#eef0ff;max-width:1100px;margin:auto;padding:16px}}
h1,h2{{margin:18px 0 10px}}header{{display:flex;justify-content:space-between;align-items:center}}
input,textarea,button,.btn{{font:inherit;padding:8px 11px;border-radius:9px;border:1px solid #a855f7;background:#10142b;color:#fff;text-decoration:none}}
button,.btn{{background:#3b1578;cursor:pointer;display:inline-block}}
.card{{background:#0e1230;border:1px solid #232857;border-radius:14px;padding:14px;margin:12px 0;overflow-x:auto}}
.stats{{display:flex;flex-wrap:wrap;gap:10px}}.stats div{{flex:1;min-width:130px;background:#0e1230;border:1px solid #232857;border-radius:14px;padding:12px}}
.stats b{{display:block;font-size:26px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px}}
.wide{{grid-column:1/-1}}table{{width:100%;border-collapse:collapse}}th,td{{padding:8px;border-bottom:1px solid #252a4d;text-align:left}}
th,.mut{{color:#9aa0c8;font-weight:400}}form.row{{display:flex;flex-wrap:wrap;gap:5px;margin:0}}.ok{{color:#5eead4}}.warn{{color:#fbbf24}}.bad{{color:#ff8f9d}}
code{{word-break:break-all}}</style>{body}</html>"""

def node_state(host):
    """Отчёт агента: зелёный, жёлтый (высокая нагрузка) или красный (молчит, Xray остановлен)."""
    n = NODES.get(host)
    if not n:
        return "<span class=mut>нет агента</span>"
    age = time.time() - n["at"]
    if age > 180 or not n["xray"]:
        return f"<span class=bad>● {'Xray остановлен' if age <= 180 else 'нет связи'}</span>"
    busy = n["load"] > 90 or n["memory"] > 90 or n["disk"] > 90
    return (f"<span class={'warn' if busy else 'ok'}>●</span> CPU {n['load']}% · память {n['memory']}% · диск {n['disk']}%"
            f"<br><span class=mut>трафик с запуска: {n['traffic']:.1f} ГБ</span>")

def play_note(user):
    until = user.get("play", {}).get("until", 0)
    if not user.get("play"):
        return ""
    return f"<br><span class=mut>Google Play {'до ' + time.strftime('%d.%m.%Y', time.localtime(until)) if until > time.time() else 'не активна'}</span>"

def play_block(hidden):
    key = play_key()
    if key:
        return f"""<p class=ok>Настроено: {html.escape(key['client_email'])}</p><form method=post action=/admin class=row>{hidden}
<button name=action value=playoff onclick="return confirm('Удалить ключ?')">Удалить ключ</button></form>"""
    return f"""<p class=mut>Вставьте содержимое JSON-ключа сервисного аккаунта. Без него покупки не проверяются.</p>
<form method=post action=/admin class=grid>{hidden}<textarea class=wide name=key rows=4 required></textarea>
<button name=action value=playkey>Сохранить ключ</button></form>"""

def login_page(error=""):
    return shell(f"""<div class=card style="max-width:340px;margin:60px auto"><h2>Krypton: вход</h2>
<p class=bad>{html.escape(error)}</p><form method=post action=/admin/login class=grid>
<input class=wide type=password name=password placeholder="Пароль админки" autofocus required>
{'<input class=wide name=code inputmode=numeric placeholder="Код из аутентификатора" required>' if totp_secret() else ''}
<button class=wide>Войти</button></form></div>""")

def flag(code):
    return "".join(chr(127397 + ord(c)) for c in code)

def reachable(row):
    """Открыт ли порт сервера. Это ещё не проверка самого VPN."""
    u = urlsplit(row["link"])
    try:
        socket.create_connection((u.hostname, u.port), timeout=3).close()
        return row["id"], True
    except OSError:
        return row["id"], False

def page(error="", message="", edit="", query="", check_now=False, host=""):
    e = html.escape
    servers, users = load(), load_users()
    hidden = f"<input type=hidden name=csrf value={CSRF}>"
    state = {}
    if check_now:
        with ThreadPoolExecutor(8) as pool:
            state = dict(pool.map(reachable, servers))
    old = next((r for r in servers if r["id"] == edit), {})
    box = lambda name, text: f"<label><input type=checkbox name={name} {'checked' if old.get(name) else ''}> {text}</label>"
    rows = ""
    for r in sorted(servers, key=lambda r: (r["country"], r["name"])):
        u = urlsplit(r["link"])
        health = "" if r["id"] not in state else ("<span class=ok>отвечает</span>" if state[r["id"]] else "<span class=bad>не отвечает</span>")
        marks = " ".join(t for t, on in (("Plus", r["plus"]), ("личные ключи", r.get("personal")), ("P2P", r.get("p2p")), ("Tor", r.get("tor"))) if on)
        rows += f"""<tr><td>{flag(r['country'])} {e(r['country'])}</td><td>{e(r['name'])}</td><td>{e(u.hostname)}:{u.port}</td>
<td>{'Android' if u.scheme == 'vless' else 'Chrome'}</td><td>{node_state(u.hostname)}</td><td>{marks}</td><td>{'виден' if r['on'] else '<span class=mut>скрыт</span>'} {health}</td>
<td><form method=post action=/admin class=row>{hidden}<input type=hidden name=id value="{r['id']}"><a class=btn href="/admin?edit={r['id']}#form">Изменить</a>
<button name=action value=toggle>{'Скрыть' if r['on'] else 'Показать'}</button>
<button name=action value=delete onclick="return confirm('Удалить сервер?')">Удалить</button></form></td></tr>"""
    people = ""
    for mail, u in users.items():
        if query.lower() not in mail:
            continue
        people += f"""<tr><td>{e(mail)}</td><td>{'Plus' if is_plus(u) else 'Free'}{' до ' + '.'.join(u['plus_until'].split('-')[::-1]) if u.get('plus_until') else ''}{play_note(u)}</td>
<td>{'<span class=bad>заблокирован</span>' if u.get('blocked') else '<span class=ok>активен</span>'}</td><td>{e(u.get('created', '—'))}</td><td>{len(u.get('tokens', []))} из {u.get('devices', 5)}</td>
<td><form method=post action=/admin class=row>{hidden}<input type=hidden name=email value="{e(mail)}">
<button name=action value=userplus>{'Забрать Plus' if u['plus'] else 'Дать Plus'}</button>
<input name=days type=number min=1 max=3650 placeholder=дней style=width:80px><button name=action value=userdays>Plus на срок</button>
<input name=devices type=number min=1 max=20 value={u.get('devices', 5)} style=width:60px><button name=action value=userdevices>Лимит устройств</button>
<button name=action value=userlogout>Выйти везде</button>
<button name=action value=userblock>{'Разблокировать' if u.get('blocked') else 'Заблокировать'}</button>
<input name=password placeholder="новый пароль" autocomplete=off size=14><button name=action value=userpass>Сменить</button>
<button name=action value=userdel onclick="return confirm('Удалить пользователя?')">Удалить</button></form></td></tr>"""
    stats = "".join(f"<div><b>{n}</b><span class=mut>{t}</span></div>" for t, n in (
        ("серверов", len(servers)), ("стран", len({r['country'] for r in servers if r['on']})),
        ("пользователей", len(users)), ("с Plus", sum(is_plus(u) for u in users.values())),
        ("заблокировано", sum(bool(u.get('blocked')) for u in users.values()))))
    return shell(f"""<header><h1>Krypton</h1><form method=post action=/admin class=row>{hidden}<button name=action value=logout>Выйти</button></form></header>
<p class=bad>{e(error)}</p><p class=ok>{e(MESSAGES.get(message, ''))}</p><div class=stats>{stats}</div>
<div class=card id=form><h2>{'Изменить сервер' if old else 'Добавить сервер'}</h2><form method=post action=/admin class=grid>{hidden}
<input type=hidden name=id value="{old.get('id', '')}">
<input name=country placeholder="Код страны (NL, DE, US)" maxlength=2 value="{e(old.get('country', ''))}" required>
<input name=name placeholder="Название (Амстердам 1)" maxlength=60 value="{e(old.get('name', ''))}" required>
<input class=wide name=link placeholder="vless://... или https://логин:пароль@домен:8444" value="{e(old.get('link', ''))}" autocomplete=off required>
<div class=wide>{box('personal', 'личные ключи (на сервере запущен setup-node.sh)')}<br>{box('plus', 'только Plus')}
{box('p2p', 'P2P разрешён')} {box('tor', 'выход через Tor настроен')}</div>
<button name=action value={'save' if old else 'add'}>{'Сохранить' if old else 'Добавить сервер'}</button>{'<a class=btn href=/admin>Отмена</a>' if old else ''}</form></div>
<div class=card><h2>Серверы</h2><p><a class=btn href="/admin?check=1">Проверить доступность</a></p>
<table><tr><th>Страна<th>Название<th>Адрес<th>Для<th>Нагрузка<th>Метки<th>Состояние<th></tr>{rows}</table>{'' if rows else '<p class=mut>Серверов пока нет. Добавьте первый в форме выше.</p>'}</div>
<div class=card><h2>Пользователи</h2>
<form method=get action=/admin class=row><input name=q placeholder="Поиск по почте" value="{e(query)}"><button>Найти</button></form>
<table><tr><th>Почта<th>Тариф<th>Статус<th>Создан<th>Устройства<th></tr>{people}</table>{'' if people else '<p class=mut>Никого не найдено.</p>' if query else '<p class=mut>Пользователей пока нет. Они появятся после регистрации в приложении.</p>'}
<h2>Создать пользователя</h2><form method=post action=/admin class=row>{hidden}<input type=email name=email placeholder="Почта" required>
<input name=password placeholder="Пароль (от 8 символов)" autocomplete=off required><label><input type=checkbox name=plus> Plus</label>
<button name=action value=usercreate>Создать</button></form></div>
<div class=card><h2>vpn-admin (главная панель)</h2><p>{e(BRIDGE.status) if BRIDGE.api else 'Не подключена. Подключается командой setup-vpnadmin.sh.'}</p></div>
<div class=card><h2>Google Play</h2>{play_block(hidden)}</div>
<div class=card><h2>Защита и копии</h2>{security(hidden)}
<p><a class=btn href=/admin/backup>Скачать резервную копию</a> <span class=mut>Внутри ключи серверов и хэши паролей, храните в секрете.</span></p></div>
<div class=card><h2>Журнал действий</h2>{''.join(f'<div>{e(line)}</div>' for line in history()) or '<p class=mut>Пока пусто.</p>'}</div>
<div class=card><h2>Подключение приложения</h2><p>Настройки → «Адрес админки»: <code>https://{e(host)}</code></p></div>""")

def security(hidden):
    if totp_secret():
        return f"""<p class=ok>Вход с кодом включён.</p><form method=post action=/admin class=row>{hidden}
<input name=code placeholder="Текущий код" required><button name=action value=totpoff>Выключить</button></form>"""
    if PENDING.get("secret"):
        return f"""<p>Добавьте в Google Authenticator ключ (вручную): <code>{PENDING['secret']}</code><br>и введите код из приложения.</p>
<form method=post action=/admin class=row>{hidden}<input name=code placeholder="Код" required><button name=action value=totpon>Подтвердить</button></form>"""
    return f"""<form method=post action=/admin class=row>{hidden}<button name=action value=totpnew>Включить вход с кодом (2FA)</button></form>"""

def admin_action(f):
    """Возвращает (код сообщения, текст ошибки)."""
    action = f.get("action")
    if action == "usercreate":
        code, reply = account("register", f.get("email", ""), f.get("password", ""))
        if code != 200:
            return "", reply["error"]
    if action == "totpnew":
        PENDING["secret"] = base64.b32encode(secrets.token_bytes(20)).decode()
        return "", ""
    if action in ("totpon", "totpoff"):
        secret = PENDING.get("secret") if action == "totpon" else totp_secret()
        if not secret or not code_ok(secret, f.get("code", "")):
            return "", "Неверный код"
        if action == "totpoff":
            os.remove(TOTP)
            return "no2fa", ""
        with open(os.open(TOTP, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as out:
            out.write(PENDING.pop("secret"))
        return "2fa", ""
    if action == "playoff":
        os.remove(PLAY_KEY)
        ACCESS.clear()
        return "deleted", ""
    if action == "playkey":
        try:
            key = json.loads(f.get("key", ""))
            if not (key["type"] == "service_account" and key["client_email"] and "PRIVATE KEY" in key["private_key"]):
                raise ValueError
            ACCESS.clear()
            access_token(key)  # сразу проверяем, что Google принимает ключ
        except (ValueError, KeyError, TypeError):
            return "", "Это не JSON-ключ сервисного аккаунта"
        except (urllib.error.URLError, OSError, subprocess.CalledProcessError):
            return "", "Google не принял ключ"
        with open(os.open(PLAY_KEY, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
            json.dump(key, out)
        return "play", ""
    with LOCK:
        if action in ("add", "save"):
            country, name, link = f.get("country", "").upper(), f.get("name", ""), f.get("link", "")
            error = check(country, name, link)
            if error:
                return "", error
            fields = {"country": country, "name": name, "link": link} | {k: k in f for k in ("personal", "plus", "p2p", "tor")}
            rows = load()
            if action == "add":
                rows.append({"id": uuid.uuid4().hex, "on": True} | fields)
            else:
                for r in rows:
                    if r["id"] == f.get("id"):
                        r.update(fields)
            save(rows)
            return ("added" if action == "add" else "saved"), ""
        if action in ("delete", "toggle"):
            rows = load()
            if action == "delete":
                rows = [r for r in rows if r["id"] != f.get("id")]
            else:
                for r in rows:
                    if r["id"] == f.get("id"):
                        r["on"] = not r["on"]
            save(rows)
            return ("deleted" if action == "delete" else "toggled"), ""
        users = load_users()
        user = users.get(f.get("email", "").strip().lower())
        if not user:
            return "", "Пользователь не найден"
        message = "toggled"
        if action == "usercreate":
            user["plus"], user["tokens"], message = "plus" in f, [], "user"
        elif action == "userdel":
            del users[f["email"].strip().lower()]
            message = "deleted"
        elif action == "userblock":
            user["blocked"] = not user.get("blocked")
        elif action == "userplus":
            user["plus"], user["plus_until"] = not user["plus"], ""
        elif action in ("userdays", "userdevices"):
            field = "days" if action == "userdays" else "devices"
            limit = 3650 if field == "days" else 20
            value = f.get(field, "")
            if not (value.isdigit() and 1 <= int(value) <= limit):
                return "", f"Введите число от 1 до {limit}"
            if field == "days":
                user["plus"] = True
                user["plus_until"] = time.strftime("%Y-%m-%d", time.localtime(time.time() + int(value) * 86400))
            else:
                user["devices"] = int(value)
                user["tokens"] = user.get("tokens", [])[-int(value):]
        elif action == "userlogout":
            user["tokens"] = []
        elif action == "userpass":
            password = f.get("password", "")
            if not 8 <= len(password) <= 128:
                return "short", ""
            user["salt"] = secrets.token_hex(16)
            user["hash"], user["tokens"], message = digest(password, user["salt"]), [], "password"
        save_users(users)
        return message, ""

class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body, kind="text/html", extra=()):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def ip(self):
        return self.headers.get("X-Forwarded-For", self.client_address[0]).split(",")[-1].strip()

    def session(self):
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == "krypton" and SESSIONS.get(token_hash(value), 0) > time.time():
                return token_hash(value)
        return None

    def cookie(self, value, age):
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
        return ("Set-Cookie", f"krypton={value}; Path=/admin; Max-Age={age}; HttpOnly; SameSite=Strict{secure}")

    def login(self, f):
        now = time.time()
        key = "admin " + self.ip()
        recent = [t for t in HITS.get(key, []) if now - t < 600]
        if len(recent) >= 10:
            return self.reply(429, login_page("Слишком много попыток, подождите 10 минут"))
        secret = totp_secret()
        if not hmac.compare_digest(f.get("password", "").encode(), PASSWORD.encode()) or secret and not code_ok(secret, f.get("code", "")):
            HITS[key] = recent + [now]
            audit(f"неудачный вход в админку с {self.ip()}")
            time.sleep(1)  # замедляет перебор пароля
            return self.reply(401, login_page("Неверный пароль или код" if secret else "Неверный пароль"))
        audit(f"вход в админку с {self.ip()}")
        token = secrets.token_urlsafe(32)
        SESSIONS[token_hash(token)] = now + 12 * 3600
        self.reply(303, "", extra=[("Location", "/admin"), self.cookie(token, 12 * 3600)])

    def send_json(self, code, value):
        self.reply(code, json.dumps(value, ensure_ascii=False), "application/json")

    def api_account(self):
        ip = self.ip()
        now = time.time()
        recent = [t for t in HITS.get(ip, []) if now - t < 600]
        if len(recent) >= 20:
            return self.send_json(429, {"error": "Слишком много попыток, подождите"})
        HITS[ip] = recent + [now]
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= 4096:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            email, password = str(body["email"]), str(body["password"])
        except (ValueError, KeyError, TypeError):
            return self.send_json(400, {"error": "Неверный запрос"})
        code, value = account(self.path.rsplit("/", 1)[1], email, password)
        BRIDGE.wake.set()
        self.send_json(code, value)

    def api_play(self):
        key, now = "play " + self.ip(), time.time()
        recent = [t for t in HITS.get(key, []) if now - t < 600]
        if len(recent) >= 30:
            return self.send_json(429, {"error": "Слишком много попыток, подождите"})
        HITS[key] = recent + [now]
        email, user = find_user(self.headers.get("Authorization", "").removeprefix("Bearer "))
        if not user:
            return self.send_json(401, {"error": "Войдите заново"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= 4096:
                raise ValueError
            purchase = str(json.loads(self.rfile.read(size))["purchaseToken"])
        except (ValueError, KeyError, TypeError):
            return self.send_json(400, {"error": "Неверный запрос"})
        code, value = claim(email, purchase)
        BRIDGE.wake.set()
        self.send_json(code, value)

    def node_report(self):
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        if not NODE_KEY or not hmac.compare_digest(token.encode(), NODE_KEY.encode()):
            return self.send_json(401, {"error": "Неверный ключ сервера"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= 2048:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            NODES[str(body["host"])[:253]] = {"at": time.time(), "xray": bool(body["xray"]), "load": int(body["load"]),
                                               "memory": int(body["memory"]), "disk": int(body["disk"]),
                                               "traffic": float(body["traffic"])}
        except (ValueError, KeyError, TypeError):
            return self.send_json(400, {"error": "Неверный запрос"})
        self.send_json(200, {})

    def do_GET(self):
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        if self.path == "/api/me":
            email, user = find_user(token)
            if not user:
                return self.send_json(401, {"error": "Войдите заново"})
            return self.send_json(200, {"email": email, "plus": is_plus(user)})
        if self.path.startswith("/api/node?host="):
            if not NODE_KEY or not hmac.compare_digest(token.encode(), NODE_KEY.encode()):
                return self.send_json(401, {"error": "Неверный ключ сервера"})
            return self.send_json(200, {"users": node_users(self.path.split("=", 1)[1])})
        if self.path == "/api/servers":
            email = find_user(token)[0]
            if email:
                BRIDGE.wait_for(email)
            return self.send_json(200, visible("vless://", token))
        if self.path == "/api/chrome":
            # без личного ключа Plus-серверы отдаются только аккаунту с Plus
            user = find_user(token)[1]
            plus = bool(user and is_plus(user) and not user.get("blocked"))
            return self.send_json(200, [r for r in visible("https://", token) if plus or not r["plus"]])
        if self.path == "/admin/backup" and self.session():
            audit("скачана резервная копия")
            data = json.dumps({"servers": load(), "users": load_users()}, ensure_ascii=False, indent=1)
            return self.reply(200, data, "application/json",
                              [("Content-Disposition", "attachment; filename=krypton-backup.json")])
        url = urlsplit(self.path)
        if url.path != "/admin":
            return self.reply(404, "Нет такой страницы")
        if not self.session():
            return self.reply(200, login_page())
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.reply(200, page(message=q.get("m", ""), edit=q.get("edit", ""), query=q.get("q", ""),
                             check_now="check" in q, host=self.headers.get("Host", "")))

    def do_POST(self):
        if self.path in ("/api/register", "/api/login"):
            return self.api_account()
        if self.path == "/api/play":
            return self.api_play()
        if self.path == "/api/node/status":
            return self.node_report()
        if self.path not in ("/admin", "/admin/login"):
            return self.reply(404, "Нет такой страницы")
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 < size <= 16384:
            return self.reply(400, "Неверный запрос")
        f = {k: v[0].strip() for k, v in parse_qs(self.rfile.read(size).decode()).items()}
        if self.path == "/admin/login":
            return self.login(f)
        session = self.session()
        if not session:
            return self.reply(401, login_page("Войдите заново"))
        host = self.headers.get("Host", "")
        if not hmac.compare_digest(f.get("csrf", "").encode(), CSRF.encode()):
            return self.reply(403, page("Страница устарела, повторите действие", host=host))
        if f.get("action") == "logout":
            SESSIONS.pop(session, None)
            return self.reply(303, "", extra=[("Location", "/admin"), self.cookie("", 0)])
        message, error = admin_action(f)
        BRIDGE.wake.set()
        if not error and f.get("action") != "totpnew":
            audit(f"{f.get('action')} {f.get('email') or f.get('name') or f.get('id', '')}")
        if error:
            return self.reply(400, page(error, host=host))
        self.reply(303, "", extra=[("Location", "/admin?m=" + message)])

if __name__ == "__main__":
    if len(PASSWORD) < 12:
        raise SystemExit("Задайте ADMIN_PASSWORD длиной не меньше 12 символов")
    threading.Thread(target=rechecker, daemon=True).start()
    BRIDGE.start()
    ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("PORT", 8080))), Handler).serve_forever()
