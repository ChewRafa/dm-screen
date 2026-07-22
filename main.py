import sqlite3
import json
import random
import uuid
import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
from datetime import datetime

from fastapi import FastAPI, Request, Form, HTTPException, UploadFile, File
from fastapi.responses import RedirectResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import bcrypt
from starlette.middleware.sessions import SessionMiddleware

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "campaign.db"
UPLOAD_PATH = BASE_DIR / "static" / "uploads"
MAX_IMAGE_DIM = 3000

# SSE event bus for VTT live updates
_vtt_clients: dict[int, list[asyncio.Queue]] = {}

async def notify_vtt(map_id: int):
    if map_id in _vtt_clients:
        queues = list(_vtt_clients[map_id])
        for q in queues:
            await q.put("refresh")

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield

app = FastAPI(lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=os.getenv("DMSECRET_KEY", "dmscreen-secret-change-in-production"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    if exc.status_code == 303 and "Location" in exc.headers:
        return RedirectResponse(url=exc.headers["Location"], status_code=303)
    return templates.TemplateResponse(request, "error.html", {"request": request, "status_code": exc.status_code, "detail": exc.detail}, status_code=exc.status_code)


def from_json(value):
    try:
        return json.loads(value) if value else {}
    except (json.JSONDecodeError, TypeError):
        return {}


templates.env.filters["from_json"] = from_json


def flash(request: Request, message: str, type: str = "success"):
    flashes = request.session.setdefault("_flashes", [])
    flashes.append({"message": message, "type": type})


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        );
        PRAGMA user_version = 0;
    """)
    # migration to v1: add z_index to map_tokens
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < 1:
        try:
            conn.execute("ALTER TABLE map_tokens ADD COLUMN z_index INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError:
            pass
        conn.execute("PRAGMA user_version = 1")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS campaigns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            world TEXT DEFAULT '',
            description TEXT DEFAULT '',
            plot_threads TEXT DEFAULT '',
            tags TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS npcs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            campaign_id INTEGER DEFAULT NULL,
            name TEXT NOT NULL,
            stats TEXT DEFAULT '{}',
            description TEXT DEFAULT '',
            backstory TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS sessions_tbl (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            date TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS maps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            campaign_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            image_path TEXT NOT NULL,
            grid_size INTEGER NOT NULL DEFAULT 50,
            width INTEGER NOT NULL DEFAULT 0,
            height INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS map_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            map_id INTEGER NOT NULL,
            npc_id INTEGER DEFAULT NULL,
            label TEXT NOT NULL DEFAULT '',
            color TEXT NOT NULL DEFAULT '#3388ff',
            shape TEXT NOT NULL DEFAULT 'circle',
            size INTEGER NOT NULL DEFAULT 1,
            grid_x INTEGER NOT NULL DEFAULT 0,
            grid_y INTEGER NOT NULL DEFAULT 0,
            z_index INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (map_id) REFERENCES maps(id) ON DELETE CASCADE,
            FOREIGN KEY (npc_id) REFERENCES npcs(id) ON DELETE SET NULL
        );
    """)
    conn.commit()
    conn.close()





def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def get_user(request: Request):
    return request.session.get("user_id")


# ===================== AUTH =====================

@app.get("/login")
def login_page(request: Request):
    if get_user(request):
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"request": request})


@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()
    if user and verify_password(password, user["password_hash"]):
        request.session["user_id"] = user["id"]
        request.session["username"] = user["username"]
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"request": request, "error": "Invalid username or password"})


@app.get("/register")
def register_page(request: Request):
    if get_user(request):
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(request, "register.html", {"request": request})


@app.post("/register")
def register(request: Request, username: str = Form(...), password: str = Form(...)):
    if len(username) < 3 or len(password) < 4:
        return templates.TemplateResponse(request, "register.html", {"request": request, "error": "Username must be 3+ characters, password 4+ characters"})
    conn = get_db()
    try:
        conn.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)", (username, hash_password(password)))
        conn.commit()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        request.session["user_id"] = user["id"]
        request.session["username"] = user["username"]
        return RedirectResponse(url="/", status_code=303)
    except sqlite3.IntegrityError:
        return templates.TemplateResponse(request, "register.html", {"request": request, "error": "Username already exists"})
    finally:
        conn.close()


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


# ===================== GUARD =====================

def require_auth(request: Request):
    user_id = get_user(request)
    if not user_id:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user_id


# ===================== HOME =====================

@app.get("/")
def home(request: Request):
    user_id = require_auth(request)
    conn = get_db()
    campaigns = conn.execute(
        "SELECT * FROM campaigns WHERE user_id = ? ORDER BY updated_at DESC LIMIT 5", (user_id,)
    ).fetchall()
    npcs = conn.execute(
        """SELECT npcs.*, campaigns.name as campaign_name FROM npcs
        LEFT JOIN campaigns ON npcs.campaign_id = campaigns.id
        WHERE npcs.user_id = ? ORDER BY npcs.updated_at DESC LIMIT 5""", (user_id,)
    ).fetchall()
    conn.close()
    return templates.TemplateResponse(request, "home.html", {
        "request": request, "campaigns": campaigns, "npcs": npcs,
        "username": request.session.get("username")
    })


# ===================== CAMPAIGNS =====================

@app.get("/campaigns")
def campaigns_list(request: Request):
    user_id = require_auth(request)
    conn = get_db()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY updated_at DESC", (user_id,)).fetchall()
    conn.close()
    return templates.TemplateResponse(request, "campaigns.html", {
        "request": request, "campaigns": campaigns,
        "username": request.session.get("username")
    })


@app.post("/campaigns")
def campaigns_create(
    request: Request,
    name: str = Form(...),
    world: str = Form(""),
    description: str = Form(""),
    plot_threads: str = Form(""),
    tags: str = Form(""),
):
    user_id = require_auth(request)
    conn = get_db()
    conn.execute(
        "INSERT INTO campaigns (user_id, name, world, description, plot_threads, tags) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, name, world, description, plot_threads, tags)
    )
    conn.commit()
    conn.close()
    flash(request, f'Campaign "{name}" created')
    return RedirectResponse(url="/campaigns", status_code=303)


@app.post("/campaigns/{campaign_id}/update")
def campaigns_update(
    request: Request,
    campaign_id: int,
    name: str = Form(...),
    world: str = Form(""),
    description: str = Form(""),
    plot_threads: str = Form(""),
    tags: str = Form(""),
):
    user_id = require_auth(request)
    conn = get_db()
    conn.execute(
        "UPDATE campaigns SET name=?, world=?, description=?, plot_threads=?, tags=?, updated_at=datetime('now') WHERE id=? AND user_id=?",
        (name, world, description, plot_threads, tags, campaign_id, user_id)
    )
    conn.commit()
    conn.close()
    flash(request, f'Campaign "{name}" updated')
    return RedirectResponse(url="/campaigns", status_code=303)


@app.post("/campaigns/{campaign_id}/clone")
def campaigns_clone(request: Request, campaign_id: int):
    user_id = require_auth(request)
    conn = get_db()
    c = conn.execute("SELECT * FROM campaigns WHERE id=? AND user_id=?", (campaign_id, user_id)).fetchone()
    if not c:
        conn.close()
        raise HTTPException(status_code=404)
    conn.execute(
        "INSERT INTO campaigns (user_id, name, world, description, plot_threads, tags) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, f"{c['name']} (Copy)", c["world"], c["description"], c["plot_threads"], c["tags"])
    )
    conn.commit()
    conn.close()
    flash(request, f'Campaign "{c["name"]}" cloned')
    return RedirectResponse(url="/campaigns", status_code=303)


@app.post("/campaigns/{campaign_id}/delete")
def campaigns_delete(request: Request, campaign_id: int):
    user_id = require_auth(request)
    conn = get_db()
    conn.execute("DELETE FROM campaigns WHERE id=? AND user_id=?", (campaign_id, user_id))
    conn.commit()
    conn.close()
    flash(request, "Campaign deleted")
    return RedirectResponse(url="/campaigns", status_code=303)


# ===================== NPCS =====================

@app.get("/npcs")
def npcs_list(request: Request):
    user_id = require_auth(request)
    conn = get_db()
    npcs = conn.execute(
        """SELECT npcs.*, campaigns.name as campaign_name FROM npcs
        LEFT JOIN campaigns ON npcs.campaign_id = campaigns.id
        WHERE npcs.user_id = ? ORDER BY npcs.updated_at DESC""", (user_id,)
    ).fetchall()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    conn.close()
    return templates.TemplateResponse(request, "npcs.html", {
        "request": request, "npcs": npcs, "campaigns": campaigns,
        "username": request.session.get("username")
    })


@app.post("/npcs")
def npcs_create(
    request: Request,
    name: str = Form(...),
    campaign_id: int = Form(0),
    description: str = Form(""),
    backstory: str = Form(""),
    stat_hp: int = Form(10),
    stat_ac: int = Form(10),
    stat_str: int = Form(10),
    stat_dex: int = Form(10),
    stat_con: int = Form(10),
    stat_int: int = Form(10),
    stat_wis: int = Form(10),
    stat_cha: int = Form(10),
):
    user_id = require_auth(request)
    stats = json.dumps({
        "hp": stat_hp, "ac": stat_ac,
        "str": stat_str, "dex": stat_dex, "con": stat_con,
        "int": stat_int, "wis": stat_wis, "cha": stat_cha
    })
    cid = campaign_id if campaign_id > 0 else None
    conn = get_db()
    conn.execute(
        "INSERT INTO npcs (user_id, campaign_id, name, stats, description, backstory) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, cid, name, stats, description, backstory)
    )
    conn.commit()
    conn.close()
    flash(request, f'NPC "{name}" created')
    return RedirectResponse(url="/npcs", status_code=303)


@app.post("/npcs/{npc_id}/update")
def npcs_update(
    request: Request,
    npc_id: int,
    name: str = Form(...),
    campaign_id: int = Form(0),
    description: str = Form(""),
    backstory: str = Form(""),
    stat_hp: int = Form(10),
    stat_ac: int = Form(10),
    stat_str: int = Form(10),
    stat_dex: int = Form(10),
    stat_con: int = Form(10),
    stat_int: int = Form(10),
    stat_wis: int = Form(10),
    stat_cha: int = Form(10),
):
    user_id = require_auth(request)
    stats = json.dumps({
        "hp": stat_hp, "ac": stat_ac,
        "str": stat_str, "dex": stat_dex, "con": stat_con,
        "int": stat_int, "wis": stat_wis, "cha": stat_cha
    })
    cid = campaign_id if campaign_id > 0 else None
    conn = get_db()
    conn.execute(
        "UPDATE npcs SET name=?, campaign_id=?, stats=?, description=?, backstory=?, updated_at=datetime('now') WHERE id=? AND user_id=?",
        (name, cid, stats, description, backstory, npc_id, user_id)
    )
    conn.commit()
    conn.close()
    flash(request, f'NPC "{name}" updated')
    return RedirectResponse(url="/npcs", status_code=303)


@app.post("/npcs/{npc_id}/delete")
def npcs_delete(request: Request, npc_id: int):
    user_id = require_auth(request)
    conn = get_db()
    conn.execute("DELETE FROM npcs WHERE id=? AND user_id=?", (npc_id, user_id))
    conn.commit()
    conn.close()
    flash(request, "NPC deleted")
    return RedirectResponse(url="/npcs", status_code=303)


# ===================== COMBAT =====================

@app.get("/combat")
def combat_page(request: Request, campaign_id: int = None):
    user_id = require_auth(request)
    conn = get_db()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    conn.close()
    return templates.TemplateResponse(request, "combat.html", {
        "request": request, "campaigns": campaigns,
        "selected_campaign_id": campaign_id,
        "username": request.session.get("username")
    })


@app.get("/combat/npcs")
def combat_npcs(request: Request, campaign_id: int):
    user_id = require_auth(request)
    conn = get_db()
    npcs = conn.execute(
        "SELECT id, name, stats FROM npcs WHERE user_id=? AND campaign_id=? ORDER BY name",
        (user_id, campaign_id)
    ).fetchall()
    conn.close()
    result = []
    for n in npcs:
        stats = from_json(n["stats"])
        result.append({
            "id": n["id"],
            "name": n["name"],
            "hp": stats.get("hp", 10),
            "ac": stats.get("ac", 10),
        })
    return JSONResponse(result)


VALID_DICE = {"d4", "d6", "d8", "d10", "d12", "d20", "d100"}

@app.post("/combat/roll")
async def combat_roll(request: Request):
    require_auth(request)
    data = await request.json()
    dice_type = data.get("dice", "d20")
    if dice_type not in VALID_DICE:
        return JSONResponse({"error": f"Invalid dice type: {dice_type}"}, status_code=400)
    count = int(data.get("count", 1))
    if count < 1 or count > 100:
        count = 1
    sides = int(dice_type[1:])
    rolls = [random.randint(1, sides) for _ in range(count)]
    total = sum(rolls)
    return JSONResponse({"rolls": rolls, "total": total, "dice": dice_type})


# ===================== SESSIONS =====================

@app.get("/sessions")
def sessions_list(request: Request):
    user_id = require_auth(request)
    conn = get_db()
    sessions = conn.execute(
        """SELECT sessions_tbl.*, campaigns.name as campaign_name FROM sessions_tbl
        JOIN campaigns ON sessions_tbl.campaign_id = campaigns.id
        WHERE campaigns.user_id = ? ORDER BY sessions_tbl.date DESC""", (user_id,)
    ).fetchall()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    conn.close()
    return templates.TemplateResponse(request, "sessions.html", {
        "request": request, "sessions": sessions, "campaigns": campaigns,
        "username": request.session.get("username")
    })


@app.post("/sessions")
def sessions_create(
    request: Request,
    campaign_id: int = Form(...),
    title: str = Form(...),
    date: str = Form(""),
    notes: str = Form(""),
):
    user_id = require_auth(request)
    conn = get_db()
    camp = conn.execute("SELECT id FROM campaigns WHERE id=? AND user_id=?", (campaign_id, user_id)).fetchone()
    if not camp:
        conn.close()
        raise HTTPException(status_code=404)
    conn.execute("INSERT INTO sessions_tbl (campaign_id, title, date, notes) VALUES (?, ?, ?, ?)",
                 (campaign_id, title, date, notes))
    conn.commit()
    conn.close()
    flash(request, f'Session "{title}" created')
    return RedirectResponse(url="/sessions", status_code=303)


@app.post("/sessions/{session_id}/update")
def sessions_update(
    request: Request,
    session_id: int,
    campaign_id: int = Form(...),
    title: str = Form(...),
    date: str = Form(""),
    notes: str = Form(""),
):
    user_id = require_auth(request)
    conn = get_db()
    camp = conn.execute("SELECT id FROM campaigns WHERE id=? AND user_id=?", (campaign_id, user_id)).fetchone()
    if not camp:
        conn.close()
        raise HTTPException(status_code=404)
    conn.execute(
        "UPDATE sessions_tbl SET campaign_id=?, title=?, date=?, notes=? WHERE id=?",
        (campaign_id, title, date, notes, session_id)
    )
    conn.commit()
    conn.close()
    flash(request, f'Session "{title}" updated')
    return RedirectResponse(url="/sessions", status_code=303)


@app.post("/sessions/{session_id}/delete")
def sessions_delete(request: Request, session_id: int):
    user_id = require_auth(request)
    conn = get_db()
    conn.execute(
        "DELETE FROM sessions_tbl WHERE id=? AND campaign_id IN (SELECT id FROM campaigns WHERE user_id=?)",
        (session_id, user_id)
    )
    conn.commit()
    conn.close()
    flash(request, "Session deleted")
    return RedirectResponse(url="/sessions", status_code=303)


# ===================== SEARCH =====================

@app.get("/search")
def search(request: Request, q: str = ""):
    user_id = require_auth(request)
    q = q.strip()
    campaigns = []
    npcs = []
    if q:
        conn = get_db()
        pattern = f"%{q}%"
        campaigns = conn.execute(
            "SELECT * FROM campaigns WHERE user_id=? AND (name LIKE ? OR world LIKE ? OR description LIKE ? OR tags LIKE ?)",
            (user_id, pattern, pattern, pattern, pattern)
        ).fetchall()
        npcs = conn.execute(
            """SELECT npcs.*, campaigns.name as campaign_name FROM npcs
            LEFT JOIN campaigns ON npcs.campaign_id = campaigns.id
            WHERE npcs.user_id=? AND (npcs.name LIKE ? OR npcs.description LIKE ?)""",
            (user_id, pattern, pattern)
        ).fetchall()
        conn.close()
    return templates.TemplateResponse(request, "search.html", {
        "request": request, "campaigns": campaigns, "npcs": npcs, "query": q,
        "username": request.session.get("username")
    })


# ===================== MAPS =====================

def validate_image_size(contents: bytes) -> tuple[int, int] | None:
    try:
        from PIL import Image
        import io
        img = Image.open(io.BytesIO(contents))
        w, h = img.size
        if w > MAX_IMAGE_DIM or h > MAX_IMAGE_DIM:
            return None
        return (w, h)
    except ImportError:
        return (0, 0)
    except Exception:
        return None


@app.get("/maps")
def maps_list(request: Request, campaign_id: int = None):
    user_id = require_auth(request)
    conn = get_db()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    maps = []
    if campaign_id:
        maps = conn.execute(
            "SELECT * FROM maps WHERE campaign_id = ? AND campaign_id IN (SELECT id FROM campaigns WHERE user_id = ?) ORDER BY updated_at DESC",
            (campaign_id, user_id)
        ).fetchall()
    conn.close()
    return templates.TemplateResponse(request, "maps_list.html", {
        "request": request, "campaigns": campaigns, "maps": maps,
        "selected_campaign_id": campaign_id,
        "username": request.session.get("username")
    })


@app.post("/maps")
def maps_create(
    request: Request,
    name: str = Form(...),
    campaign_id: int = Form(...),
    grid_size: int = Form(50),
    file: UploadFile = File(...),
):
    user_id = require_auth(request)

    ext = os.path.splitext(file.filename or "image.png")[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
        flash(request, "Invalid file type. Allowed: PNG, JPG, GIF, WebP", "error")
        return RedirectResponse(url="/maps", status_code=303)

    contents = file.file.read()

    dims = validate_image_size(contents)
    if dims is None:
        flash(request, f"Image too large. Max {MAX_IMAGE_DIM}x{MAX_IMAGE_DIM}px", "error")
        return RedirectResponse(url="/maps", status_code=303)
    w, h = dims

    unique_name = f"{uuid.uuid4().hex}{ext}"
    file_path = UPLOAD_PATH / unique_name
    with open(file_path, "wb") as f:
        f.write(contents)

    conn = get_db()
    camp = conn.execute("SELECT id FROM campaigns WHERE id=? AND user_id=?", (campaign_id, user_id)).fetchone()
    if not camp:
        conn.close()
        flash(request, "Campaign not found", "error")
        return RedirectResponse(url="/maps", status_code=303)

    conn.execute(
        "INSERT INTO maps (campaign_id, name, image_path, grid_size, width, height) VALUES (?, ?, ?, ?, ?, ?)",
        (campaign_id, name, f"static/uploads/{unique_name}", grid_size, w, h)
    )
    conn.commit()
    conn.close()
    flash(request, f'Map "{name}" created')
    return RedirectResponse(url="/maps", status_code=303)


@app.get("/maps/{map_id}")
def maps_view(request: Request, map_id: int):
    user_id = require_auth(request)
    conn = get_db()
    m = conn.execute("SELECT * FROM maps WHERE id=?", (map_id,)).fetchone()
    if not m:
        conn.close()
        raise HTTPException(status_code=404)
    npcs = conn.execute(
        "SELECT id, name FROM npcs WHERE campaign_id=? ORDER BY name",
        (m["campaign_id"],)
    ).fetchall()
    conn.close()
    return templates.TemplateResponse(request, "map_view.html", {
        "request": request, "map": m, "npcs": npcs,
        "username": request.session.get("username") if request.session.get("user_id") else None
    })


@app.get("/maps/{map_id}/vtt")
def maps_vtt(request: Request, map_id: int):
    conn = get_db()
    m = conn.execute("SELECT * FROM maps WHERE id=?", (map_id,)).fetchone()
    if not m:
        conn.close()
        raise HTTPException(status_code=404)
    conn.close()
    return templates.TemplateResponse(request, "vtt_view.html", {
        "request": request, "map": m,
    })


@app.get("/maps/{map_id}/events")
async def maps_events(request: Request, map_id: int):
    queue: asyncio.Queue = asyncio.Queue()
    _vtt_clients.setdefault(map_id, []).append(queue)

    async def event_stream():
        try:
            while True:
                msg = await queue.get()
                yield f"event: token-update\ndata: {msg}\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            if map_id in _vtt_clients and queue in _vtt_clients[map_id]:
                _vtt_clients[map_id].remove(queue)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/maps/{map_id}/update")
def maps_update(request: Request, map_id: int, name: str = Form(...), grid_size: int = Form(50)):
    user_id = require_auth(request)
    conn = get_db()
    m = conn.execute("SELECT * FROM maps WHERE id=? AND campaign_id IN (SELECT id FROM campaigns WHERE user_id=?)",
                     (map_id, user_id)).fetchone()
    if not m:
        conn.close()
        raise HTTPException(status_code=404)
    conn.execute("UPDATE maps SET name=?, grid_size=?, updated_at=datetime('now') WHERE id=?", (name, grid_size, map_id))
    conn.commit()
    conn.close()
    flash(request, f'Map "{name}" updated')
    return RedirectResponse(url=f"/maps/{map_id}", status_code=303)


@app.post("/maps/{map_id}/delete")
def maps_delete(request: Request, map_id: int):
    user_id = require_auth(request)
    conn = get_db()
    m = conn.execute(
        "SELECT * FROM maps WHERE id=? AND campaign_id IN (SELECT id FROM campaigns WHERE user_id=?)",
        (map_id, user_id)
    ).fetchone()
    if not m:
        conn.close()
        raise HTTPException(status_code=404)
    image_path = m["image_path"]
    conn.execute("DELETE FROM maps WHERE id=?", (map_id,))
    conn.commit()
    conn.close()
    if image_path:
        try:
            os.remove(BASE_DIR / image_path)
        except OSError:
            pass
    flash(request, "Map deleted")
    return RedirectResponse(url="/maps", status_code=303)


# ===================== MAP TOKENS =====================

@app.get("/maps/{map_id}/tokens")
def tokens_list(request: Request, map_id: int):
    conn = get_db()
    tokens = conn.execute(
        "SELECT map_tokens.*, npcs.name as npc_name FROM map_tokens "
        "LEFT JOIN npcs ON map_tokens.npc_id = npcs.id "
        "WHERE map_tokens.map_id=? ORDER BY map_tokens.z_index ASC, map_tokens.created_at ASC",
        (map_id,)
    ).fetchall()
    conn.close()
    return JSONResponse([dict(t) for t in tokens])


@app.post("/maps/{map_id}/tokens")
async def tokens_create(request: Request, map_id: int):
    require_auth(request)
    data = await request.json()
    conn = get_db()
    m = conn.execute("SELECT id FROM maps WHERE id=?", (map_id,)).fetchone()
    if not m:
        conn.close()
        return JSONResponse({"error": "Map not found"}, status_code=404)
    cur = conn.execute(
        "INSERT INTO map_tokens (map_id, npc_id, label, color, shape, size, grid_x, grid_y) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (map_id, data.get("npc_id"), data.get("label", ""),
         data.get("color", "#3388ff"), data.get("shape", "circle"),
         data.get("size", 1), data.get("grid_x", 0), data.get("grid_y", 0))
    )
    conn.commit()
    await notify_vtt(map_id)
    token_id = cur.lastrowid
    token = conn.execute("SELECT * FROM map_tokens WHERE id=?", (token_id,)).fetchone()
    conn.close()
    return JSONResponse(dict(token))


@app.post("/maps/{map_id}/tokens/{token_id}/update")
async def tokens_update(request: Request, map_id: int, token_id: int):
    require_auth(request)
    data = await request.json()
    conn = get_db()
    token = conn.execute("SELECT * FROM map_tokens WHERE id=? AND map_id=?", (token_id, map_id)).fetchone()
    if not token:
        conn.close()
        return JSONResponse({"error": "Token not found"}, status_code=404)
    updates = []
    params = []
    for field in ("grid_x", "grid_y", "label", "color", "shape", "size", "npc_id"):
        if field in data:
            updates.append(f"{field}=?")
            params.append(data[field])
    if updates:
        params.append(token_id)
        conn.execute(f"UPDATE map_tokens SET {', '.join(updates)} WHERE id=?", params)
        conn.commit()
    await notify_vtt(map_id)
    token = conn.execute("SELECT * FROM map_tokens WHERE id=?", (token_id,)).fetchone()
    conn.close()
    return JSONResponse(dict(token))


@app.post("/maps/{map_id}/tokens/{token_id}/delete")
async def tokens_delete(request: Request, map_id: int, token_id: int):
    require_auth(request)
    conn = get_db()
    conn.execute("DELETE FROM map_tokens WHERE id=? AND map_id=?", (token_id, map_id))
    conn.commit()
    await notify_vtt(map_id)
    conn.close()
    return JSONResponse({"ok": True})