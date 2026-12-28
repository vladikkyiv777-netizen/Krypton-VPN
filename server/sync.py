#!/usr/bin/env python3
"""Krypton: берёт из админки список пользователей и обновляет ключи Xray на этом сервере."""
import json, os, secrets, subprocess, urllib.parse, urllib.request, uuid

CFG = os.environ.get("XRAY_CONFIG", "/usr/local/etc/xray/config.json")

def apply(cfg, users):
    for inbound in cfg["inbounds"]:
        if inbound["protocol"] == "vless":
            flow = "xtls-rprx-vision" if inbound["streamSettings"].get("security") == "reality" else ""
            inbound["settings"]["clients"] = [{"id": u, "flow": flow, "email": u} for u in users] or [
                {"id": str(uuid.uuid4()), "flow": flow, "email": "nobody"}]
        elif inbound.get("tag") == "krypton-chrome":
            # Пустой список у Xray означает вход без пароля, поэтому без пользователей ставится случайный.
            inbound["settings"]["accounts"] = [{"user": u[:8], "pass": u} for u in users] or [
                {"user": secrets.token_hex(8), "pass": secrets.token_hex(16)}]
    return cfg

def key(cfg):
    """Для сравнения: случайная заглушка не должна перезапускать Xray каждую минуту."""
    copy = json.loads(json.dumps(cfg))
    for inbound in copy["inbounds"]:
        for client in inbound.get("settings", {}).get("clients", []):
            if client.get("email") == "nobody":
                client["id"] = "-"
        for account in inbound.get("settings", {}).get("accounts", []):
            if account["user"] != account["pass"][:8]:
                account.update(user="-", **{"pass": "-"})
    return copy

def status():
    """Нагрузка этого сервера для админки."""
    with open("/proc/meminfo") as f:
        mem = {line.split(":")[0]: int(line.split()[1]) for line in f}
    with open("/proc/net/dev") as f:
        nets = [line.split(":") for line in f.readlines()[2:]]
    disk = os.statvfs("/")
    return {"host": os.environ["HOST"],
            "xray": subprocess.run(["systemctl", "is-active", "-q", "xray"]).returncode == 0,
            "load": min(100, round(os.getloadavg()[0] / os.cpu_count() * 100)),
            "memory": round(100 - mem["MemAvailable"] * 100 / mem["MemTotal"]),
            "disk": round(100 - disk.f_bavail * 100 / disk.f_blocks),
            "traffic": sum(int(v.split()[0]) + int(v.split()[8]) for n, v in nets if n.strip() != "lo") / 1e9}

def main():
    url = os.environ["PANEL"].rstrip("/") + "/api/node?host=" + urllib.parse.quote(os.environ["HOST"])
    if not url.startswith("https://"):
        raise SystemExit("PANEL должен начинаться с https://")
    try:
        report = urllib.request.Request(os.environ["PANEL"].rstrip("/") + "/api/node/status", json.dumps(status()).encode(),
                                        {"Authorization": "Bearer " + os.environ["NODE_KEY"]})
        urllib.request.urlopen(report, timeout=10).close()
    except Exception as e:  # без отчёта ключи всё равно должны обновляться
        print("отчёт не отправлен:", e)
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + os.environ["NODE_KEY"]})
    with urllib.request.urlopen(request, timeout=15) as reply:  # при ошибке ключи не меняются
        users = json.load(reply)["users"]
    with open(CFG) as f:
        old = json.load(f)
    new = apply(json.loads(json.dumps(old)), users)
    if key(new) == key(old):
        return
    tmp = CFG + ".new.json"
    with open(tmp, "w") as f:
        json.dump(new, f, indent=1)
    os.chmod(tmp, 0o644)
    subprocess.run(["xray", "run", "-test", "-config", tmp], check=True, stdout=subprocess.DEVNULL)
    os.replace(tmp, CFG)
    subprocess.run(["systemctl", "restart", "xray"], check=True)

if __name__ == "__main__":
    main()
