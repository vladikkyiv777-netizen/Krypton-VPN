"""Связь с vpn-admin v2 — главной панелью управления.

vpn-admin хранит серверы и пользователей; Krypton заводит там аккаунты из приложения,
выдаёт им клиентов на всех Reality-интерфейсах и отдаёт приложению готовые ссылки.
Только стандартная библиотека.
"""
import hashlib, http.cookiejar, json, os, re, threading, time
import urllib.error, urllib.request
from urllib.parse import quote

URL = os.environ.get("VPN_ADMIN_URL", "").rstrip("/")
USER = os.environ.get("VPN_ADMIN_USER", "admin")
PASSWORD = os.environ.get("VPN_ADMIN_PASSWORD", "")


class Api:
    """HTTP API vpn-admin с входом по сессии."""

    def __init__(self, url, user, password):
        self.url, self.user, self.password = url, user, password
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def send(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data, {"Content-Type": "application/json"}, method=method)
        with self.opener.open(request, timeout=90) as reply:  # действия идут на сервер по SSH
            text = reply.read()
        return json.loads(text) if text.strip() else None

    def call(self, method, path, body=None):
        try:
            return self.send(method, path, body)
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise
        self.send("POST", "/auth/login", {"username": self.user, "password": self.password})
        return self.send(method, path, body)


def interfaces(api, previous):
    """Включённые Reality-интерфейсы всех серверов. Недоступный сервер сохраняет прошлые данные."""
    found, errors = {}, []
    for server in api.call("GET", "/servers/") or []:
        if not server.get("interfaces"):
            continue
        try:
            resources = api.call("GET", f"/servers/{server['id']}/providers/xray/resources") or []
        except (OSError, ValueError) as e:
            errors.append(f"сервер {server['name']}: {e}")
            found.update({k: v for k, v in previous.items() if v["server"] == server["id"]})
            continue
        info = server.get("info") or {}
        tags = [str(t).strip() for t in info.get("tags") or []]
        for item in resources:
            spec = item.get("spec") or {}
            if item.get("kind") != "Interface" or not spec.get("reality") or spec.get("disabled"):
                continue
            # всё, что меняет клиентскую ссылку
            signature = json.dumps([(server.get("ssh") or {}).get("host"), spec], sort_keys=True)
            found[item["id"]] = {
                "server": server["id"],
                "name": server["name"],
                "country": next((t.upper() for t in tags if re.fullmatch("[A-Za-z]{2}", t)), ""),
                "plus": "plus" in (t.lower() for t in tags),
                "sign": hashlib.sha256(signature.encode()).hexdigest(),
            }
    return found, errors


class Bridge:
    def __init__(self, path, accounts, is_plus, api=None):
        """accounts() возвращает {почта: пользователь} из Krypton."""
        self.path, self.accounts, self.is_plus = path, accounts, is_plus
        self.api = api or (Api(URL, USER, PASSWORD) if URL else None)
        self.wake, self.done, self.passes = threading.Event(), threading.Condition(), 0
        self.status = "ещё не проверялась"
        try:
            with open(path, encoding="utf-8") as f:
                self.state = json.load(f)
        except (FileNotFoundError, ValueError):
            self.state = {"users": {}, "servers": {}}

    def save(self):
        tmp = self.path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(self.state, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def sync(self):
        """Один проход: приводит vpn-admin и выдаваемые ссылки в соответствие с аккаунтами."""
        api, old = self.api, self.state
        servers, errors = interfaces(api, old["servers"])
        remote = {u["id"]: u for u in api.call("GET", "/users/") or []}
        by_name = {u["name"]: u for u in remote.values() if u.get("description") == "krypton"}
        users = {}
        for email, account in self.accounts().items():
            before = old["users"].get(email, {})
            record = users[email] = {"id": before.get("id"), "links": dict(before.get("links", {}))}
            try:
                self.sync_user(email, account, record, remote, by_name, servers, old["servers"])
            except (OSError, ValueError, KeyError) as e:
                record["links"] = {}  # не знаем, что на сервере, — лучше не выдавать
                errors.append(f"{email}: {e}")
        # удалённые в Krypton аккаунты убираются и из vpn-admin
        for email, before in old["users"].items():
            if email not in users and before.get("id") in remote:
                try:
                    api.call("DELETE", f"/users/{before['id']}")
                except (OSError, ValueError) as e:
                    users[email] = {"id": before["id"], "links": {}}
                    errors.append(f"{email}: {e}")
        self.state = {"users": users, "servers": servers}
        self.save()
        self.status = ("ошибки: " + "; ".join(errors[:3])) if errors else \
            f"работает, Reality-подключений: {len(servers)}"

    def sync_user(self, email, account, record, remote, by_name, servers, old_servers):
        api = self.api
        user = remote.get(record["id"]) or by_name.get(email)
        if not user:
            # Удалён в vpn-admin — доступ закрыт. Пустой список значит, что базу панели создали заново.
            if record["id"] and remote:
                record.update(links={}, removed=True)
                return
            user = api.call("POST", "/users", {"name": email, "description": "krypton"})
        record["id"] = user["id"]
        allowed = not user.get("disabled") and not account.get("blocked")
        eligible = {i: allowed and (self.is_plus(account) or not s["plus"]) for i, s in servers.items()}
        peers = {p["interface"]: p for p in user.get("peers") or []}
        missing = [i for i, ok in eligible.items() if ok and i not in peers]
        for iface in missing:
            api.call("POST", f"/users/{user['id']}/peers",
                     {"name": "u" + user["id"][:8], "interfaceId": iface, "allowedIps": []})
        if missing:
            peers = {p["interface"]: p for p in api.call("GET", f"/users/{user['id']}").get("peers") or []}
        links = {}
        for iface, ok in eligible.items():
            peer = peers.get(iface)
            if not peer:
                continue
            if bool(peer.get("disabled")) == ok:
                api.call("POST", f"/users/{user['id']}/peers/disabled", {"publicKey": peer["pk"], "disabled": not ok})
            if not ok:
                continue
            link = record["links"].get(iface)
            if not link or old_servers.get(iface, {}).get("sign") != servers[iface]["sign"]:
                key = quote(peer["pk"], safe="/+=")
                link = api.call("GET", f"/users/{user['id']}/peers/{key}?format=config")["config"]
            links[iface] = link
        record["links"] = links

    def rows(self, email, account):
        """Серверы аккаунта в формате /api/servers."""
        record = self.state["users"].get(email)
        if not record or account.get("blocked"):
            return []
        out = []
        for iface, link in record["links"].items():
            server = self.state["servers"].get(iface)
            if server and (self.is_plus(account) or not server["plus"]):
                out.append({"id": "va-" + iface, "country": server["country"], "name": server["name"],
                            "plus": server["plus"], "link": link, "p2p": False, "tor": False})
        return out

    def wait_for(self, email, timeout=15):
        """Новому аккаунту даём время получить ключи, прежде чем ответить приложению."""
        if not self.api or email in self.state["users"]:
            return
        with self.done:
            self.wake.set()
            self.done.wait_for(lambda: email in self.state["users"], timeout)

    def run(self):
        while True:
            self.wake.clear()
            try:
                self.sync()
            except Exception as e:  # поток не должен умирать из-за ответа панели
                self.status = f"нет связи: {e}"
            with self.done:
                self.done.notify_all()
            self.wake.wait(60)

    def start(self):
        if self.api:
            threading.Thread(target=self.run, daemon=True).start()
