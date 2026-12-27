#!/usr/bin/env python3
"""Админка и список серверов Krypton. Только стандартная библиотека.
Запуск: ADMIN_PASSWORD='длинный-пароль' python3 server.py  (слушает 127.0.0.1:8080, HTTPS даёт Caddy)"""
import base64, hashlib, hmac, html, json, os, secrets, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, parse_qs, urlsplit

PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
DB = os.environ.get("DB_FILE", "servers.json")
CSRF = secrets.token_urlsafe(32)
LOCK = threading.Lock()
USERS = os.environ.get("USERS_FILE", "users.json")
NODE_KEY = os.environ.get("NODE_KEY", "")  # ключ, по которому VPN-серверы берут список пользователей
HITS = {}  # попытки входа по адресам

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
            return json.load(f)
    except FileNotFoundError:
        return {}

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
    user = find_user(token)[1]
    if user and user.get("blocked"):
        user = None
    out = []
    for r in load():
        if not r["on"] or not r["link"].startswith(scheme):
            continue
        link = r["link"]
        if r.get("personal"):
            if not user or (r["plus"] and not user["plus"]):
                continue
            u = urlsplit(link)
            key = user["uuid"] if u.scheme == "vless" else user["uuid"][:8] + ":" + user["uuid"]
            link = u._replace(netloc=quote(key, safe=":") + "@" + u.netloc.rsplit("@", 1)[1]).geturl()
        out.append({k: r[k] for k in ("id", "country", "name", "plus")}
                   | {"link": link, "p2p": r.get("p2p", False), "tor": r.get("tor", False)})
    return out

def node_users(host):
    """Кого пускать на VPN-сервер с этим адресом. Только Plus, если все его записи Plus."""
    rows = [r for r in load() if r["on"] and r.get("personal") and urlsplit(r["link"]).hostname == host]
    if not rows:
        return []
    plus_only = all(r["plus"] for r in rows)
    return [u["uuid"] for u in load_users().values()
            if "uuid" in u and not u.get("blocked") and (u["plus"] or not plus_only)]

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
            user = users[email] = {"salt": salt, "hash": digest(password, salt), "plus": False}
        elif not user or not hmac.compare_digest(user["hash"], digest(password, user["salt"])):
            return 401, {"error": "Неверная почта или пароль"}
        token = secrets.token_urlsafe(32)
        user.setdefault("uuid", str(uuid.uuid4()))
        # до пяти устройств одновременно
        user["tokens"] = (user.get("tokens", []) + [token_hash(token)])[-5:]
        save_users(users)
    return 200, {"token": token, "email": email, "plus": user["plus"]}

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

def page(error=""):
    e = html.escape
    rows = "".join(f"""<tr><td>{e(r['country'])}</td><td>{e(r['name'])}</td><td>{e(urlsplit(r['link']).hostname)}</td>
<td>{'Plus' if r['plus'] else 'Free'}</td><td>{'виден' if r['on'] else 'скрыт'}</td><td>
<form method=post><input type=hidden name=csrf value={CSRF}><input type=hidden name=id value="{r['id']}">
<button name=action value=toggle>Скрыть/показать</button>
<button name=action value=delete onclick="return confirm('Удалить?')">Удалить</button></form></td></tr>""" for r in load())
    people = "".join(f"""<tr><td>{e(m)}</td><td>{'Plus' if u['plus'] else 'Free'}</td><td>
<form method=post><input type=hidden name=csrf value={CSRF}><input type=hidden name=email value="{e(m)}">
<button name=action value=userplus>Дать/забрать Plus</button>
<button name=action value=userblock>{'Разблокировать' if u.get('blocked') else 'Заблокировать'}</button>
<button name=action value=userdel onclick="return confirm('Удалить?')">Удалить</button></form></td></tr>""" for m, u in load_users().items())
    return f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Krypton: серверы</title><style>body{{font:16px system-ui;background:#070a1a;color:#eef0ff;max-width:900px;margin:auto;padding:16px}}
input,button{{font:inherit;padding:9px;border-radius:9px;border:1px solid #a855f7;background:#10142b;color:#fff;margin:3px 0}}
.f input:not([type=checkbox]){{width:100%;box-sizing:border-box}}button{{background:#3b1578}}td{{padding:6px;border-bottom:1px solid #252a4d}}div{{overflow-x:auto}}</style>
<h1>Серверы</h1><p style="color:#ff6fae">{e(error)}</p>
<form method=post class=f><input type=hidden name=csrf value={CSRF}>
<input name=country placeholder="Код страны (NL, DE, US)" maxlength=2 required>
<input name=name placeholder="Название (Амстердам 1)" maxlength=60 required>
<input name=link placeholder="vless://... или https://логин:пароль@домен:8444" required autocomplete=off>
<label><input type=checkbox name=personal> личные ключи (на сервере запущен setup-node.sh)</label><br>
<label><input type=checkbox name=plus> только Plus</label>
<label><input type=checkbox name=p2p> P2P разрешён</label>
<label><input type=checkbox name=tor> выход через Tor настроен</label><br><button name=action value=add>Добавить сервер</button></form>
<div><table>{rows}</table></div><h1>Пользователи</h1><div><table>{people}</table></div>"""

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

    def authed(self):
        want = "Basic " + base64.b64encode(("admin:" + PASSWORD).encode()).decode()
        if hmac.compare_digest(self.headers.get("Authorization", "").encode(), want.encode()):
            return True
        if self.headers.get("Authorization"):
            time.sleep(1)  # замедляет перебор пароля
        self.reply(401, "Нужен пароль", extra=[("WWW-Authenticate", 'Basic realm="kokon"')])
        return False

    def send_json(self, code, value):
        self.reply(code, json.dumps(value, ensure_ascii=False), "application/json")

    def api_account(self):
        ip = self.headers.get("X-Forwarded-For", self.client_address[0]).split(",")[-1].strip()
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
        self.send_json(*account(self.path.rsplit("/", 1)[1], email, password))

    def do_GET(self):
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        if self.path == "/api/me":
            email, user = find_user(token)
            if not user:
                return self.send_json(401, {"error": "Войдите заново"})
            return self.send_json(200, {"email": email, "plus": user["plus"]})
        if self.path.startswith("/api/node?host="):
            if not NODE_KEY or not hmac.compare_digest(token.encode(), NODE_KEY.encode()):
                return self.send_json(401, {"error": "Неверный ключ сервера"})
            return self.send_json(200, {"users": node_users(self.path.split("=", 1)[1])})
        if self.path == "/api/servers":
            return self.send_json(200, visible("vless://", token))
        if self.path == "/api/chrome":
            # без личного ключа Plus-серверы отдаются только аккаунту с Plus
            user = find_user(token)[1]
            plus = bool(user and user["plus"] and not user.get("blocked"))
            return self.send_json(200, [r for r in visible("https://", token) if plus or not r["plus"]])
        if self.path != "/admin":
            return self.reply(404, "Нет такой страницы")
        if self.authed():
            self.reply(200, page())

    def do_POST(self):
        if self.path in ("/api/register", "/api/login"):
            return self.api_account()
        if self.path != "/admin" or not self.authed():
            return
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 < size <= 16384:
            return self.reply(400, "Неверный запрос")
        f = {k: v[0].strip() for k, v in parse_qs(self.rfile.read(size).decode()).items()}
        if not hmac.compare_digest(f.get("csrf", "").encode(), CSRF.encode()):
            return self.reply(403, page("Страница устарела, повторите действие"))
        with LOCK:
            rows = load()
            if f.get("action") == "add":
                country, name, link = f.get("country", "").upper(), f.get("name", ""), f.get("link", "")
                error = check(country, name, link)
                if error:
                    return self.reply(400, page(error))
                rows.append({"id": uuid.uuid4().hex, "country": country, "name": name,
                             "link": link, "personal": "personal" in f, "plus": "plus" in f, "on": True,
                             "p2p": "p2p" in f, "tor": "tor" in f})
            elif f.get("action") == "delete":
                rows = [r for r in rows if r["id"] != f.get("id")]
            elif f.get("action") == "toggle":
                for r in rows:
                    if r["id"] == f.get("id"):
                        r["on"] = not r["on"]
            elif f.get("action") in ("userplus", "userblock", "userdel"):
                users = load_users()
                email = f.get("email", "")
                if email in users:
                    if f["action"] == "userdel":
                        del users[email]
                    elif f["action"] == "userblock":
                        users[email]["blocked"] = not users[email].get("blocked")
                    else:
                        users[email]["plus"] = not users[email]["plus"]
                    save_users(users)
            save(rows)
        self.reply(303, "", extra=[("Location", "/admin")])

if __name__ == "__main__":
    if len(PASSWORD) < 12:
        raise SystemExit("Задайте ADMIN_PASSWORD длиной не меньше 12 символов")
    ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("PORT", 8080))), Handler).serve_forever()
