import asyncio
import hashlib
import json
import os
import re
import time
from pathlib import Path

from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = Path(os.environ.get("RANKS_FILE", str(BASE_DIR / "ranks.json")))
CLOUD_FILE = Path(os.environ.get("CLOUDS_FILE", str(BASE_DIR / "cloud_saves.json")))
PORT = int(os.environ.get("PORT", "8080"))
WS_PORT = int(os.environ.get("WS_INNER_PORT", str(PORT + 1)))
VERSION = "5.1.2"

CLIENTS = {}  # ws -> {"pid": int, "state": dict | None, "last_seen": float}
NEXT_PID = 1
RANKS = {}  # char_id -> {"id", "name", "cls", "lv", "cp", "avatarId", "updated"}
CLOUDS = {}  # key -> {"pin": sha256, "data": {...}, "updated": ts, "chars": n}
CLOUD_LOCK = asyncio.Lock()

# ---------------- world boss ----------------
# index -> (zone name, min lv, boss name, shape, col, col2)
ZONE_TABLE = [
    ("발렌 평원", 1, "고블린 워로드 그리스크", "goblin", "#7aa03a", "#8a2a1a"),
    ("브랙우드 숲", 6, "트롤 족장 모르그", "troll", "#5a7a5a", "#3a2a1a"),
    ("던홀드 묘지", 16, "리치 말레보스", "lich", "#c8c0a8", "#5a2a8a"),
    ("칼데라 화구", 31, "와이번 이그니라", "wyvern", "#a83a1a", "#ffb03a"),
    ("블랙스파이어 성채", 41, "드레드 로드 바엘쿠르", "dread", "#2a2a36", "#ff3a3a"),
    ("실버브룩 협곡", 11, "청류 트롤 우르크", "troll", "#5aa0b0", "#2a4a5a"),
    ("미스트헤이븐 늪지", 21, "늪의 리치 모르가나", "lich", "#a8c0b8", "#3a7a6a"),
    ("프로스트피크 설원", 26, "서리 와이번 스카디", "wyvern", "#a8d8ff", "#4a7ab0"),
    ("크리스탈 동굴", 36, "수정 기사 아메티스", "dread", "#8a6ad8", "#5ad8ff"),
    ("에테르 천공 신전", 46, "천공의 수호자 아우렐", "gargoyle", "#ffd36a", "#fff"),
]
BOSS_ZONE = {"index": 99, "name": "재의 왕좌 · 보스 아레나", "minLv": 1, "boss": "재의 왕좌 수호자 아쉬라크", "shape": "dread", "col": "#2a1a36", "col2": "#ff6a3a"}
BOSS_ZONE_INDEX = 99
WB_RESPAWN = 120.0  # seconds between world bosses
WB_TOP_BONUS = [{"gold": 800, "rune": 3, "ruby": 5}, {"gold": 500, "rune": 2, "ruby": 3}, {"gold": 300, "rune": 1, "ruby": 1}]
def wb_hp_scale(n):
    if n <= 0:
        return 1.0
    if n == 1:
        return 1.0
    if n == 2:
        return 1.6
    if n <= 4:
        return 2.2
    if n <= 8:
        return 3.0
    if n <= 16:
        return 4.2
    return 5.5
def wb_top_rows():
    top = sorted(WB_ATTACK.items(), key=lambda kv: kv[1]["dmg"], reverse=True)
    total = sum(a["dmg"] for _, a in top) or 1
    rows = []
    for pid, a in top[:5]:
        if a["dmg"] > 0:
            rows.append({"pid": pid, "name": a.get("name") or f"모험가#{pid}", "dmg": a["dmg"], "share": round(a["dmg"] / total, 4)})
    return rows, total
WB = {
    "active": False,
    "name": "",
    "zone": 0,
    "zoneName": "",
    "lv": 1,
    "hp": 0,
    "maxHp": 0,
    "shape": "goblin",
    "col": "#7aa03a",
    "col2": "#8a2a1a",
    "attackers": 0,
    "next": 0.0,
    "spawned": 0.0,
}
WB_ATTACK = {}  # pid -> {"name": str, "dmg": int, "cid": str}
WB_DIRTY = False
WB_LAST_BCAST = 0.0

STATIC_MIME = {
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".png": "image/png",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
}

CORS = [
    ("Access-Control-Allow-Origin", "*"),
    ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"),
    ("Access-Control-Allow-Headers", "Content-Type"),
    ("Access-Control-Max-Age", "86400"),
]


def load_ranks():
    global RANKS
    try:
        if DATA_FILE.exists():
            data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                RANKS = data
    except Exception:
        RANKS = {}


def save_ranks():
    try:
        tmp = DATA_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(RANKS, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, DATA_FILE)
    except Exception:
        pass


def load_clouds():
    global CLOUDS
    try:
        if CLOUD_FILE.exists():
            data = json.loads(CLOUD_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                CLOUDS = data
    except Exception:
        CLOUDS = {}


def save_clouds():
    try:
        tmp = CLOUD_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(CLOUDS, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, CLOUD_FILE)
    except Exception:
        pass


def pin_hash(pin: str) -> str:
    return hashlib.sha256(("ashcrown:" + str(pin)).encode("utf-8")).hexdigest()


def build_ranks_payload():
    online_ids = {
        c["state"]["id"]
        for c in CLIENTS.values()
        if c.get("state") and c["state"].get("id")
    }
    rows = []
    for cid, r in RANKS.items():
        rows.append(
            {
                "id": cid,
                "name": r.get("name", "모험가"),
                "cls": r.get("cls", "vanguard"),
                "lv": int(r.get("lv", 1)),
                "cp": int(r.get("cp", 0)),
                "avatarId": r.get("avatarId", ""),
                "online": cid in online_ids,
            }
        )
    rows.sort(key=lambda x: x["cp"], reverse=True)
    top = [dict(r, rank=i + 1) for i, r in enumerate(rows[:20])]
    return {"t": "ranks", "top": top, "online": len(CLIENTS)}


async def broadcast(msg_dict, exclude=None):
    if not CLIENTS:
        return
    raw = json.dumps(msg_dict, ensure_ascii=False)
    dead = []
    for ws in list(CLIENTS.keys()):
        if ws is exclude:
            continue
        try:
            await ws.send(raw)
        except Exception:
            dead.append(ws)
    for ws in dead:
        await cleanup_client(ws)


async def send_to_pid(pid, msg_dict):
    raw = json.dumps(msg_dict, ensure_ascii=False)
    for ws, info in list(CLIENTS.items()):
        if info.get("pid") == pid:
            try:
                await ws.send(raw)
                return True
            except Exception:
                await cleanup_client(ws)
                return False
    return False


def wb_payload():
    return {
        "t": "wb",
        "active": WB["active"],
        "name": WB["name"],
        "zone": WB["zone"],
        "zoneName": WB["zoneName"],
        "lv": WB["lv"],
        "hp": max(0, WB["hp"]),
        "maxHp": WB["maxHp"],
        "shape": WB["shape"],
        "col": WB["col"],
        "col2": WB["col2"],
        "attackers": len([a for a in WB_ATTACK.values() if a["dmg"] > 0]),
        "next": WB["next"],
        "now": time.time(),
        "top": wb_top_rows()[0],
        "totalDmg": wb_top_rows()[1],
        "bossZone": BOSS_ZONE_INDEX,
    }


def pick_wb_zone():
    return BOSS_ZONE_INDEX

def spawn_world_boss(force_zone=None):
    global WB
    zi = BOSS_ZONE_INDEX
    zn = BOSS_ZONE["name"]
    name = BOSS_ZONE["boss"]
    shape = BOSS_ZONE["shape"]
    col = BOSS_ZONE["col"]
    col2 = BOSS_ZONE["col2"]
    best_lv = 1
    for info in CLIENTS.values():
        st = info.get("state") or {}
        try:
            lv = int(st.get("lv") or 1)
        except Exception:
            lv = 1
        if lv > best_lv:
            best_lv = lv
    lv = max(5, best_lv + 2)
    base_hp = 2200 + 900 * 5
    scale = wb_hp_scale(len(CLIENTS))
    hp = int(base_hp * scale)
    WB = {"active": True, "name": name, "zone": zi, "zoneName": zn, "lv": lv, "hp": hp, "maxHp": hp, "shape": shape, "col": col, "col2": col2, "attackers": 0, "next": 0.0, "spawned": time.time(), "spawnPlayers": len(CLIENTS), "hpScale": scale}
    WB_ATTACK.clear()
    return WB

def wb_resolve_clear():
    rows, total = wb_top_rows()
    zi = BOSS_ZONE_INDEX
    pool_gold = int(1200 + 700 * 5)
    pool_rune = int(3 + 5)
    reward = {"gold": pool_gold, "rune": pool_rune}
    per_client = []
    top_sorted = sorted(WB_ATTACK.items(), key=lambda kv: kv[1]["dmg"], reverse=True)
    for rank, (pid, a) in enumerate(top_sorted):
        if a["dmg"] <= 0:
            continue
        share = a["dmg"] / total
        gold = max(120, int(pool_gold * share))
        rune = max(1, int(round(pool_rune * share * 2)))
        bonus = {"gold": 0, "rune": 0, "ruby": 0}
        if rank < 3:
            bonus = dict(WB_TOP_BONUS[rank])
        per_client.append((pid, gold + bonus["gold"], rune + bonus["rune"], a["dmg"], round(share, 3), rank + 1, bonus))
    msg = {"t": "wb_clear", "name": WB["name"], "zone": zi, "zoneName": WB["zoneName"], "lv": WB["lv"], "top": rows, "total": total, "reward": reward, "next": WB_RESPAWN, "bonus": WB_TOP_BONUS}
    return msg, per_client

async def world_boss_loop():
    global WB_DIRTY, WB_LAST_BCAST
    spawn_world_boss()
    WB_DIRTY = True
    while True:
        await asyncio.sleep(0.25)
        try:
            now = time.time()
            if not WB["active"] and now >= WB["next"] > 0:
                spawn_world_boss()
                WB_DIRTY = True
                await broadcast({"t": "wb_spawn", **wb_payload()})
            if WB_DIRTY and now - WB_LAST_BCAST >= 0.12:
                WB_DIRTY = False
                WB_LAST_BCAST = now
                await broadcast(wb_payload())
        except Exception:
            pass


def wb_apply_hit(pid, dmg):
    """월드 보스 피해 적용. 처치되면 (clear_msg, per_client) 반환."""
    if not WB["active"] or dmg <= 0:
        return None
    st = None
    for ws, c in CLIENTS.items():
        if c.get("pid") == pid:
            st = c.get("state") or {}
            break
    if not st:
        return None
    if int(st.get("zone", -99)) != WB["zone"]:
        return None
    name = str(st.get("name") or f"모험가#{pid}")[:20]
    rec = WB_ATTACK.setdefault(pid, {"name": name, "dmg": 0, "cid": str(st.get("id") or "")})
    rec["name"] = name
    rec["dmg"] += dmg
    WB["hp"] -= dmg
    if WB["hp"] > 0:
        return None
    msg, per_client = wb_resolve_clear()
    WB["active"] = False
    WB["hp"] = 0
    WB["next"] = time.time() + WB_RESPAWN
    WB_ATTACK.clear()
    return msg, per_client


async def cleanup_client(ws):
    info = CLIENTS.pop(ws, None)
    if info is not None:
        WB_ATTACK.pop(info["pid"], None)
        await broadcast({"t": "leave", "pid": info["pid"]})
        await broadcast({"t": "online", "n": len(CLIENTS)})


def ws_process_request(connection, request):
    path = request.path.split("?", 1)[0]
    if path == "/ws":
        return None
    body = json.dumps({"ok": False, "error": "websocket only"}).encode("utf-8")
    return Response(400, "Bad Request", Headers([("Content-Type", "application/json; charset=utf-8")]), body)


async def ws_handler(ws):
    global NEXT_PID
    pid = NEXT_PID
    NEXT_PID += 1
    CLIENTS[ws] = {"pid": pid, "state": None, "last_seen": time.time()}

    try:
        await ws.send(json.dumps({"t": "hello", "pid": pid, "online": len(CLIENTS), "v": VERSION}))
        await ws.send(json.dumps(wb_payload(), ensure_ascii=False))
        await broadcast({"t": "online", "n": len(CLIENTS)}, exclude=ws)

        async for raw in ws:
            try:
                m = json.loads(raw)
            except Exception:
                continue
            if not isinstance(m, dict):
                continue

            t = m.get("t")
            if t == "state":
                s = m.get("s")
                if isinstance(s, dict):
                    s["pid"] = pid
                    CLIENTS[ws]["state"] = s
                    CLIENTS[ws]["last_seen"] = time.time()
                    cid = str(s.get("id") or f"p{pid}")
                    RANKS[cid] = {
                        "id": cid,
                        "name": str(s.get("name") or "모험가")[:20],
                        "cls": str(s.get("cls") or "vanguard"),
                        "lv": int(s.get("lv") or 1),
                        "cp": int(s.get("cp") or 0),
                        "avatarId": str(s.get("avatarId") or ""),
                        "updated": time.time(),
                    }

            elif t == "chat":
                text = re.sub(r"[\x00-\x1f]", "", str(m.get("text") or "")).strip()[:60]
                if text:
                    st = CLIENTS[ws].get("state") or {}
                    name = str(st.get("name") or f"모험가#{pid}")[:20]
                    await broadcast({"t": "chat", "name": name, "text": text})

            elif t == "whisper":
                text = re.sub(r"[\x00-\x1f]", "", str(m.get("text") or "")).strip()[:80]
                try:
                    to_pid = int(m.get("toPid"))
                except Exception:
                    to_pid = -1
                st = CLIENTS[ws].get("state") or {}
                me = {
                    "pid": pid,
                    "name": str(st.get("name") or f"모험가#{pid}")[:20],
                    "cls": str(st.get("cls") or "vanguard"),
                    "lv": int(st.get("lv") or 1),
                }
                if not text or to_pid < 0 or to_pid == pid:
                    await ws.send(json.dumps({"t": "whisper_fail", "toPid": to_pid, "why": "invalid"}))
                    continue
                target = None
                for c in CLIENTS.values():
                    if c.get("pid") == to_pid:
                        target = c.get("state") or {}
                        break
                if target is None:
                    await ws.send(
                        json.dumps({"t": "whisper_fail", "toPid": to_pid, "why": "offline"}, ensure_ascii=False)
                    )
                    continue
                to_info = {
                    "pid": to_pid,
                    "name": str(target.get("name") or f"모험가#{to_pid}")[:20],
                    "cls": str(target.get("cls") or "vanguard"),
                    "lv": int(target.get("lv") or 1),
                }
                ok = await send_to_pid(
                    to_pid,
                    {"t": "whisper", "from": me, "to": to_info, "text": text},
                )
                await ws.send(
                    json.dumps(
                        {
                            "t": "whisper",
                            "from": me,
                            "to": to_info,
                            "text": text,
                            "echo": True,
                            "delivered": bool(ok),
                        },
                        ensure_ascii=False,
                    )
                )

            elif t == "wb_hit":
                try:
                    dmg = int(m.get("dmg") or 0)
                except Exception:
                    dmg = 0
                dmg = max(0, min(50000, dmg))
                if dmg:
                    res = wb_apply_hit(pid, dmg)
                    wb_globals_mark()
                    if res:
                        msg, per_client = res
                        await broadcast(msg)
                        for p_pid, gold, rune, dmg_out, share, rank, bonus in per_client:
                            await send_to_pid(
                                p_pid,
                                {
                                    "t": "wb_reward",
                                    "gold": gold,
                                    "rune": rune,
                                    "dmg": dmg_out,
                                    "share": share,
                                    "name": msg["name"], "rank": rank, "bonus": bonus, "top": msg.get("top") or [],
                                },
                            )
                        if not CLIENTS:
                            pass

            elif t == "ranks":
                await ws.send(json.dumps(build_ranks_payload(), ensure_ascii=False))

    except Exception:
        pass
    finally:
        await cleanup_client(ws)


def wb_globals_mark():
    global WB_DIRTY
    WB_DIRTY = True


async def snapshot_loop():
    tick = 0
    while True:
        await asyncio.sleep(0.1)
        tick += 1
        if not CLIENTS:
            continue
        online = len(CLIENTS)
        items = list(CLIENTS.items())
        for ws, info in items:
            my_st = info.get("state")
            my_zone = my_st.get("zone") if my_st else None
            peers = []
            for other_ws, other_info in items:
                if other_ws is ws:
                    continue
                ost = other_info.get("state")
                if not ost:
                    continue
                if my_zone is not None and ost.get("zone") != my_zone:
                    continue
                peers.append(ost)
            try:
                await ws.send(
                    json.dumps(
                        {"t": "snap", "online": online, "peers": peers, "party": len(peers)},
                        ensure_ascii=False,
                    )
                )
            except Exception:
                pass
        if tick % 100 == 0:  # save ranks every ~10s
            save_ranks()


# ---------------- HTTP (static + cloud save) + websocket proxy ----------------
def mk_response(status, body: bytes, ctype="application/json; charset=utf-8", extra=None):
    headers = [("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-cache")]
    headers.extend(CORS)
    if extra:
        headers.extend(extra)
    return status, headers, body


def json_response(obj, status=200):
    return mk_response(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"))


REASONS = {
    200: "OK",
    204: "No Content",
    400: "Bad Request",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    413: "Payload Too Large",
    500: "Internal Server Error",
}


async def write_response(writer, status, headers, body, include_body=True):
    reason = REASONS.get(status, "OK")
    head = f"HTTP/1.1 {status} {reason}\r\n"
    for k, v in headers:
        head += f"{k}: {v}\r\n"
    head += "Connection: close\r\n\r\n"
    writer.write(head.encode("latin1"))
    if include_body and body:
        writer.write(body)
    try:
        await writer.drain()
    except Exception:
        pass


async def handle_cloud_save(payload):
    key = str(payload.get("key") or "").strip()
    pin = str(payload.get("pin") or "").strip()
    data = payload.get("data")
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,32}", key):
        return json_response({"ok": False, "error": "동기화 ID는 영문·숫자 4~32자로 입력하세요"}, 400)
    if not re.fullmatch(r"\d{4}", pin):
        return json_response({"ok": False, "error": "PIN은 숫자 4자리입니다"}, 400)
    if not isinstance(data, dict):
        return json_response({"ok": False, "error": "저장할 데이터가 없습니다"}, 400)
    raw = json.dumps(data, ensure_ascii=False)
    if len(raw.encode("utf-8")) > 2 * 1024 * 1024:
        return json_response({"ok": False, "error": "세이브 데이터가 너무 큽니다(2MB 제한)"}, 413)
    async with CLOUD_LOCK:
        cur = CLOUDS.get(key)
        if cur and cur.get("pin") != pin_hash(pin):
            return json_response({"ok": False, "error": "PIN이 일치하지 않습니다"}, 403)
        entry = {
            "pin": pin_hash(pin),
            "data": data,
            "updated": time.time(),
            "chars": len(data.get("slots") or {}) if isinstance(data.get("slots"), dict) else 0,
            "size": len(raw.encode("utf-8")),
        }
        CLOUDS[key] = entry
        await asyncio.to_thread(save_clouds)
    return json_response(
        {
            "ok": True,
            "key": key,
            "updated": entry["updated"],
            "chars": entry["chars"],
            "size": entry["size"],
            "created": not bool(cur),
        }
    )


async def handle_cloud_load(payload):
    key = str(payload.get("key") or "").strip()
    pin = str(payload.get("pin") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,32}", key):
        return json_response({"ok": False, "error": "동기화 ID를 확인하세요"}, 400)
    if not re.fullmatch(r"\d{4}", pin):
        return json_response({"ok": False, "error": "PIN은 숫자 4자리입니다"}, 400)
    entry = CLOUDS.get(key)
    if not entry:
        return json_response({"ok": False, "error": "저장된 클라우드 세이브가 없습니다"}, 404)
    if entry.get("pin") != pin_hash(pin):
        return json_response({"ok": False, "error": "PIN이 일치하지 않습니다"}, 403)
    return json_response(
        {
            "ok": True,
            "key": key,
            "updated": entry.get("updated", 0),
            "chars": entry.get("chars", 0),
            "data": entry.get("data") or {},
        }
    )


def serve_static(path):
    rel = "index.html" if path in ("", "/") else path.lstrip("/")
    target = (BASE_DIR / rel).resolve()
    if BASE_DIR in target.parents and target.is_file():
        mime = STATIC_MIME.get(target.suffix.lower(), "application/octet-stream")
        return mk_response(
            200, target.read_bytes(), mime, [("Cache-Control", "no-cache")]
        )
    return mk_response(404, b"Not Found", "text/plain; charset=utf-8")


async def pipe(r, w):
    try:
        while True:
            data = await r.read(65536)
            if not data:
                break
            w.write(data)
            await w.drain()
    except Exception:
        pass
    finally:
        try:
            if w.can_write_eof():
                w.write_eof()
        except Exception:
            pass


async def proxy_ws(reader, writer, head):
    try:
        ur, uw = await asyncio.open_connection("127.0.0.1", WS_PORT)
    except Exception:
        await write_response(writer, 502, [("Content-Type", "text/plain"), ("Content-Length", "0")], b"")
        writer.close()
        return
    try:
        uw.write(head)
        await uw.drain()
    except Exception:
        writer.close()
        return
    await asyncio.gather(pipe(reader, uw), pipe(ur, writer))
    for w in (uw, writer):
        try:
            w.close()
        except Exception:
            pass


async def http_client(reader, writer):
    try:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=25)
        except Exception:
            writer.close()
            return
        lines = head.split(b"\r\n")
        try:
            method, path, _proto = lines[0].decode("latin1").split(" ", 2)
        except Exception:
            await write_response(writer, 400, [("Content-Length", "0")], b"")
            writer.close()
            return
        headers = {}
        for ln in lines[1:]:
            if b":" in ln:
                k, v = ln.split(b":", 1)
                headers[k.decode("latin1").strip().lower()] = v.decode("latin1").strip()
        if "websocket" in headers.get("upgrade", "").lower():
            await proxy_ws(reader, writer, head)
            return

        body = b""
        try:
            clen = int(headers.get("content-length") or 0)
        except Exception:
            clen = 0
        if clen > 0:
            if clen > 4 * 1024 * 1024:
                await write_response(writer, 413, [("Content-Length", "0")], b"")
                writer.close()
                return
            body = await asyncio.wait_for(reader.readexactly(clen), timeout=25)

        path_only = path.split("?", 1)[0]
        status, hdrs, out = 404, [], b""

        if method == "OPTIONS":
            status, hdrs, out = mk_response(204, b"")
        elif path_only == "/health":
            status, hdrs, out = json_response(
                {"ok": True, "online": len(CLIENTS), "v": VERSION, "wb": wb_payload(), "clouds": len(CLOUDS)}
            )
        elif path_only == "/api/status":
            status, hdrs, out = json_response(
                {
                    "ok": True,
                    "online": len(CLIENTS),
                    "ranks_count": len(RANKS),
                    "clouds": len(CLOUDS),
                    "v": VERSION,
                    "wb": wb_payload(),
                }
            )
        elif path_only in ("/api/save", "/api/load"):
            payload = {}
            if body:
                try:
                    payload = json.loads(body.decode("utf-8"))
                except Exception:
                    payload = None
            if not isinstance(payload, dict):
                status, hdrs, out = json_response({"ok": False, "error": "JSON 본문이 필요합니다"}, 400)
            elif method != "POST":
                status, hdrs, out = json_response({"ok": False, "error": "POST만 지원합니다"}, 405)
            elif path_only == "/api/save":
                status, hdrs, out = await handle_cloud_save(payload)
            else:
                status, hdrs, out = await handle_cloud_load(payload)
        elif method in ("GET", "HEAD"):
            status, hdrs, out = serve_static(path_only)
        else:
            status, hdrs, out = json_response({"ok": False, "error": "not found"}, 404)

        await write_response(writer, status, hdrs, out, include_body=(method != "HEAD"))
        writer.close()
    except Exception:
        try:
            writer.close()
        except Exception:
            pass


async def main():
    load_ranks()
    load_clouds()
    print(f"Ash Crown MMO Server v{VERSION} starting on 0.0.0.0:{PORT} (ws inner {WS_PORT})", flush=True)
    # inner websocket server (loopback only); HTTP + upgrade proxy runs on PORT
    ws_server = await serve(
        ws_handler,
        "127.0.0.1",
        WS_PORT,
        process_request=ws_process_request,
        ping_interval=20,
        ping_timeout=20,
        max_size=1024 * 1024,
    )
    asyncio.create_task(world_boss_loop())
    asyncio.create_task(snapshot_loop())
    http_server = await asyncio.start_server(http_client, "0.0.0.0", PORT, limit=256 * 1024)
    async with ws_server, http_server:
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
