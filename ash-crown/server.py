import asyncio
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
PORT = int(os.environ.get("PORT", "8080"))

CLIENTS = {}  # ws -> {"pid": int, "state": dict | None, "last_seen": float}
NEXT_PID = 1
RANKS = {}  # char_id -> {"id", "name", "cls", "lv", "cp", "avatarId", "updated"}

STATIC_MIME = {
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".png": "image/png",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
}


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
        DATA_FILE.write_text(json.dumps(RANKS, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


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


async def cleanup_client(ws):
    info = CLIENTS.pop(ws, None)
    if info is not None:
        await broadcast({"t": "leave", "pid": info["pid"]})
        await broadcast({"t": "online", "n": len(CLIENTS)})


async def process_request(connection, request):
    path = request.path.split("?", 1)[0]
    if path == "/ws":
        return None  # proceed to WebSocket handshake

    if path == "/health":
        body = json.dumps({"ok": True, "online": len(CLIENTS)}).encode("utf-8")
        return Response(
            200,
            "OK",
            Headers([("Content-Type", "application/json; charset=utf-8"), ("Access-Control-Allow-Origin", "*")]),
            body,
        )

    if path == "/api/status":
        body = json.dumps(
            {
                "ok": True,
                "online": len(CLIENTS),
                "ranks_count": len(RANKS),
            },
            ensure_ascii=False,
        ).encode("utf-8")
        return Response(
            200,
            "OK",
            Headers([("Content-Type", "application/json; charset=utf-8"), ("Access-Control-Allow-Origin", "*")]),
            body,
        )

    rel = "index.html" if path in ("", "/") else path.lstrip("/")
    target = (BASE_DIR / rel).resolve()
    if BASE_DIR in target.parents and target.is_file():
        mime = STATIC_MIME.get(target.suffix.lower(), "application/octet-stream")
        return Response(
            200,
            "OK",
            Headers([("Content-Type", mime), ("Cache-Control", "no-cache")]),
            target.read_bytes(),
        )

    return Response(404, "Not Found", Headers([("Content-Type", "text/plain")]), b"Not Found")


async def ws_handler(ws):
    global NEXT_PID
    pid = NEXT_PID
    NEXT_PID += 1
    CLIENTS[ws] = {"pid": pid, "state": None, "last_seen": time.time()}

    try:
        await ws.send(json.dumps({"t": "hello", "pid": pid, "online": len(CLIENTS)}))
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

            elif t == "ranks":
                await ws.send(json.dumps(build_ranks_payload(), ensure_ascii=False))

    except Exception:
        pass
    finally:
        await cleanup_client(ws)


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
                await ws.send(json.dumps({"t": "snap", "online": online, "peers": peers}, ensure_ascii=False))
            except Exception:
                pass
        if tick % 100 == 0:  # save ranks every ~10s
            save_ranks()


async def main():
    load_ranks()
    print(f"Ash Crown MMO Server starting on 0.0.0.0:{PORT}", flush=True)
    async with serve(ws_handler, "0.0.0.0", PORT, process_request=process_request):
        await snapshot_loop()


if __name__ == "__main__":
    asyncio.run(main())
