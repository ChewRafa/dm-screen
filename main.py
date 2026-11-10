import sqlite3
import json
import random
import uuid
import asyncio
import re
import os
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path
from datetime import datetime

from fastapi import FastAPI, Request, Form, HTTPException, UploadFile, File
from fastapi.responses import RedirectResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import bcrypt
from starlette.middleware.sessions import SessionMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "data" / "5etools.db"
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
    ensure_fts_index()
    yield

app = FastAPI(lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=os.getenv("DMSECRET_KEY", "dmscreen-secret-change-in-production"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@app.middleware("http")
async def no_cache_static(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(HTTPException)
@app.exception_handler(StarletteHTTPException)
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


def is_htmx(request: Request) -> bool:
    """True when the request is an HTMX partial (fragment) request."""
    return request.headers.get("HX-Request") == "true"


def flash(request: Request, message: str, type: str = "success"):
    """Queue a flash message. HTMX requests carry it via HX-Trigger so the
    toast renders without a full page load; normal requests use the session."""
    if is_htmx(request):
        if not hasattr(request.state, "_hx_flashes"):
            request.state._hx_flashes = []
        request.state._hx_flashes.append({"message": message, "type": type})
    else:
        flashes = request.session.setdefault("_flashes", [])
        flashes.append({"message": message, "type": type})


def respond(request: Request, template_name: str, ctx: dict, status_code: int = 200, triggers: list | None = None):
    """Render a template.

    - HTMX request: returns the bare fragment and an ``HX-Trigger`` header
      carrying the queued toast (``dm:toast``) plus any named events.
    - Normal request: renders the full page.
    """
    resp = templates.TemplateResponse(request, template_name, ctx, status_code=status_code)
    if is_htmx(request):
        header = {}
        flashes = getattr(request.state, "_hx_flashes", [])
        if flashes:
            header["dm:toast"] = flashes[0]
        for name in (triggers or []):
            header[name] = True
        if header:
            resp.headers["HX-Trigger"] = json.dumps(header)
    return resp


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
        CREATE TABLE IF NOT EXISTS dm_screens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL DEFAULT 'My Screen',
            campaign_id INTEGER DEFAULT NULL,
            config TEXT NOT NULL DEFAULT '{}',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_dm_screens_user ON dm_screens(user_id);
    """)
    conn.commit()
    conn.close()


# ===================== 5e.tools REFERENCE DATA =====================

REF_DB_PATH = BASE_DIR / "data" / "5etools.db"

# Table name (FTS entity_type slug) -> display label for the dropdown badge
ENTITY_TABLES = {
    "monster": "Monster",
    "spell": "Spell",
    "item": "Item",
    "baseitem": "Item",
    "feat": "Feat",
    "race": "Race",
    "subrace": "Subrace",
    "class_entry": "Class",
    "subclass": "Subclass",
    "background": "Background",
    "optional_feature": "Optional Feature",
    "condition_entry": "Condition",
    "deity": "Deity",
    "language_entry": "Language",
    "action_entry": "Action",
    "char_option": "Character Option",
    "psionic": "Psionic",
    "object_entry": "Object",
    "vehicle": "Vehicle",
    "trap_entry": "Trap / Hazard",
    "reward": "Reward",
    "cult": "Cult / Boon",
    "variant_rule": "Variant Rule",
    "skill": "Skill",
    "sense": "Sense",
    "deck": "Deck",
    "encounter": "Encounter",
    "name_table": "Name Generator",
    "table_entry": "Random Table",
    "legendary_group": "Legendary Group",
    "source": "Source",
    "dm_ref_section": "DM Screen Rule",
}


def get_ref_db():
    conn = sqlite3.connect(str(REF_DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def ensure_fts_index():
    """Rebuild the FTS search index from the reference tables if it is missing."""
    if not REF_DB_PATH.exists():
        return
    conn = get_ref_db()
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fts_search'"
        ).fetchone()
        if not exists:
            import importlib.util
            spec = importlib.util.spec_from_file_location(
                "etl_5etools", str(BASE_DIR / "scripts" / "etl_5etools.py")
            )
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            print("Rebuilding full-text search index...")
            mod.build_fts_index(conn)
    finally:
        conn.close()


# ---- Entry / tag rendering -------------------------------------------------

def render_inline_tags(text, conn):
    """Convert 5e.tools inline tags ({@spell X}, {@dice 2d6}, {@dc 15}, ...) to HTML."""
    if not isinstance(text, str):
        return str(text) if text else ""

    def repl(m):
        tag = m.group(1)
        inner = m.group(2)
        parts = [p.strip() for p in inner.split("|")]
        arg = parts[0]
        if tag in ("i", "em"):
            return f"<em>{escape(arg)}</em>"
        if tag in ("b", "strong"):
            return f"<strong>{escape(arg)}</strong>"
        if tag == "s":
            return f"<s>{escape(arg)}</s>"
        if tag == "u":
            return f"<u>{escape(arg)}</u>"
        if tag == "note":
            return f"<span class='ref-note'>{escape(arg)}</span>"
        if tag == "h":
            return f"<strong>{escape(arg)}</strong>"
        if tag in ("dice", "dc", "hit", "chance", "damage", "scaledice", "skill", "lang", "sense"):
            return escape(arg)
        if tag == "link":
            url = parts[0]
            label = parts[1] if len(parts) > 1 else url
            return f'<a href="{escape(url)}" target="_blank" rel="noopener">{escape(label)}</a>'
        if tag in ("spell", "creature", "item", "condition", "class", "race", "feat"):
            table = {
                "spell": "spell", "creature": "monster", "item": "item",
                "condition": "condition_entry", "class": "class_entry",
                "race": "race", "feat": "feat",
            }[tag]
            ref = conn.execute(
                f"SELECT id, name FROM {table} WHERE lower(name) = lower(?) LIMIT 1", (arg,)
            ).fetchone()
            if ref:
                return f'<a href="/reference/{table}/{ref["id"]}">{escape(ref["name"])}</a>'
            return escape(arg)
        return escape(arg)

    return re.sub(r"\{@([a-zA-Z0-9]+)[:\s]+([^}]*)\}", repl, text)


def render_table_block(block, conn):
    labels = block.get("colLabels", [])
    rows = block.get("rows", [])
    header = "".join(f"<th>{escape(str(l))}</th>" for l in labels) if labels else ""
    body = "".join(
        f"<tr>{''.join(f'<td>{render_inline_tags(str(c), conn)}</td>' for c in row)}</tr>"
        for row in rows
    )
    return f"<table class='ref-table'><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table>"


def render_entries(blocks, conn, depth=0):
    """Render a 5e.tools entries array (strings + typed dict blocks) to HTML."""
    if not blocks:
        return ""
    out = []
    for b in blocks:
        if isinstance(b, str):
            out.append(f"<p>{render_inline_tags(b, conn)}</p>")
        elif isinstance(b, dict):
            t = b.get("type")
            if t == "entries":
                name = b.get("name")
                inner = render_entries(b.get("entries", []), conn, depth + 1)
                if name:
                    out.append(f'<h5 class="ref-entry-name">{escape(name)}</h5>{inner}')
                else:
                    out.append(inner)
            elif t == "list":
                items = []
                for it in b.get("items", []):
                    if isinstance(it, dict):
                        items.append(f"<li>{render_entries([it], conn, depth + 1)}</li>")
                    elif isinstance(it, list):
                        items.append(f"<li>{render_entries(it, conn, depth + 1)}</li>")
                    else:
                        items.append(f"<li>{render_inline_tags(it, conn)}</li>")
                out.append("<ul>" + "".join(items) + "</ul>")
            elif t == "table":
                out.append(render_table_block(b, conn))
            elif t == "quote":
                q = render_inline_tags(b.get("text", ""), conn)
                by = b.get("by")
                out.append(
                    f"<blockquote><p>{q}</p>{f'<cite>{escape(by)}</cite>' if by else ''}</blockquote>"
                )
            elif t == "inset":
                out.append(f"<div class='ref-inset'>{render_entries(b.get('entries', []), conn, depth + 1)}</div>")
            elif t == "options":
                items = []
                for o in b.get("items", []):
                    if isinstance(o, dict):
                        items.append(
                            f"<li><strong>{escape(o.get('name', ''))}</strong>"
                            f"{render_entries(o.get('entries', []), conn, depth + 1)}</li>"
                        )
                out.append(f"<ul class='ref-options'>{''.join(items)}</ul>")
            elif t == "items":
                for it in b.get("items", []):
                    if isinstance(it, dict):
                        out.append(f"<h5 class='ref-entry-name'>{escape(it.get('name', ''))}</h5>")
                        out.append(render_entries(it.get("entries", []), conn, depth + 1))
            elif t == "attack":
                parts = []
                for key in ("attackEntries", "hitEntries"):
                    for line in b.get(key, []):
                        parts.append(f"<p>{render_inline_tags(line, conn)}</p>")
                if not parts and b.get("text"):
                    parts.append(f"<p>{render_inline_tags(b['text'], conn)}</p>")
                out.append("".join(parts))
            elif t in ("abilityDc", "abilityAttackMod"):
                attrs = " ".join(b.get("attributes", []))
                out.append(f"<p><em>{escape(b.get('name', ''))}</em>{(' ' + escape(attrs)) if attrs else ''}</p>")
            else:
                if "entries" in b:
                    out.append(render_entries(b["entries"], conn, depth + 1))
                elif "name" in b:
                    out.append(f"<h5 class='ref-entry-name'>{escape(b['name'])}</h5>")
    return "".join(out)


def render_named_sections(items, conn, section_class="ref-section"):
    """Render monster-style named blocks: {name, entries}."""
    if not items:
        return ""
    out = []
    for it in items:
        if isinstance(it, dict):
            out.append(f"<h4 class='{section_class}'>{escape(it.get('name', ''))}</h4>")
            out.append(render_entries(it.get("entries", []), conn))
    return "".join(out)


def render_monster_spellcasting(spellcasting, conn):
    out = []
    ordinals = {"0": "Cantrips", "1": "1st level", "2": "2nd level", "3": "3rd level"}
    for sc in spellcasting:
        out.append(f"<h4 class='ref-section'>{escape(sc.get('name', 'Spellcasting'))}</h4>")
        out.append(render_entries(sc.get("headerEntries", []), conn))
        spells = sc.get("spells", {})
        rows = []
        for lvl in sorted(spells.keys(), key=lambda k: int(k) if str(k).isdigit() else 99):
            info = spells[lvl]
            if not isinstance(info, dict):
                continue
            slots = info.get("slots")
            spell_list = info.get("spells", [])
            label = ordinals.get(str(lvl), f"{lvl} level")
            prefix = f"{slots} slots each: " if slots else ""
            names = ", ".join(render_inline_tags(s, conn) for s in spell_list)
            rows.append(f"<tr><td>{label}</td><td>{prefix}{names}</td></tr>")
        if rows:
            out.append(f"<table class='ref-table'><tbody>{''.join(rows)}</tbody></table>")
        out.append(render_entries(sc.get("footerEntries", []), conn))
    return "".join(out)


def value_str(value_cp):
    if not value_cp:
        return None
    value_cp = int(value_cp)
    gp, rem = divmod(value_cp, 100)
    sp, cp = divmod(rem, 10)
    parts = []
    if gp:
        parts.append(f"{gp} gp")
    if sp:
        parts.append(f"{sp} sp")
    if cp:
        parts.append(f"{cp} cp")
    return ", ".join(parts)


def ability_mod(score):
    if not isinstance(score, (int, float)):
        return 0
    return (int(score) - 10) // 2


def flatten_items(items):
    if not items:
        return None
    parts = []
    for it in items:
        if isinstance(it, str):
            parts.append(it)
        elif isinstance(it, dict):
            if isinstance(it.get("immune"), list):
                parts.append(" and ".join(it["immune"]))
            if it.get("note"):
                parts.append(f"({it['note']})")
    return ", ".join(parts) if parts else None


def ability_dict_str(d):
    if not d:
        return None
    return ", ".join(f"{k} {v}" for k, v in d.items())


def speed_str(spd):
    if not isinstance(spd, dict):
        return spd
    parts = []
    for key in ("walk", "burrow", "climb", "fly", "swim"):
        v = spd.get(key)
        if v is None:
            continue
        if isinstance(v, dict):
            s = f"{v.get('number', '')} ft." + (" (hover)" if v.get("hover") else "")
        else:
            s = f"{v} ft."
        parts.append(s if key == "walk" else f"{key} {s}")
    return ", ".join(parts)


templates.env.filters["ability_mod"] = ability_mod
templates.env.filters["value_str"] = value_str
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
    stats = {
        "campaigns": conn.execute("SELECT COUNT(*) FROM campaigns WHERE user_id = ?", (user_id,)).fetchone()[0],
        "npcs": conn.execute("SELECT COUNT(*) FROM npcs WHERE user_id = ?", (user_id,)).fetchone()[0],
        "sessions": conn.execute(
            "SELECT COUNT(*) FROM sessions_tbl s JOIN campaigns c ON s.campaign_id = c.id WHERE c.user_id = ?",
            (user_id,)
        ).fetchone()[0],
        "maps": conn.execute(
            "SELECT COUNT(*) FROM maps m JOIN campaigns c ON m.campaign_id = c.id WHERE c.user_id = ?",
            (user_id,)
        ).fetchone()[0],
    }
    conn.close()
    return templates.TemplateResponse(request, "home.html", {
        "request": request, "campaigns": campaigns, "npcs": npcs, "stats": stats,
        "username": request.session.get("username")
    })


# ===================== DM SCREEN =====================

SCREEN_WIDGET_TYPES = {
    "quick_reference": {
        "label": "Quick Reference",
        "description": "A DM Screen rules section, rendered inline.",
        "default_title": "Quick Reference",
    },
    "pinned_reference": {
        "label": "Pinned References",
        "description": "Pin monsters, spells, items, and other rules for quick access.",
        "default_title": "Pinned References",
    },
    "conditions": {
        "label": "Conditions",
        "description": "Expandable condition rules with a quick filter.",
        "default_title": "Conditions",
    },
    "initiative": {
        "label": "Initiative Tracker",
        "description": "Track combat turns and import NPCs from a campaign.",
        "default_title": "Initiative",
    },
    "dice": {
        "label": "Dice Roller",
        "description": "Roll d4 through d100 with a short history.",
        "default_title": "Dice",
    },
    "random_table": {
        "label": "Random Table",
        "description": "Roll on a 5e.tools table or name generator.",
        "default_title": "Random Table",
    },
    "campaign": {
        "label": "Campaign Summary",
        "description": "Campaign details, NPCs, sessions, and map links.",
        "default_title": "Campaign",
    },
    "notes": {
        "label": "Session Notes",
        "description": "A plain-text scratchpad that saves automatically.",
        "default_title": "Session Notes",
    },
}

DEFAULT_SCREEN_CONFIG = {
    "version": 1,
    "widgets": [
        {
            "id": "default-combat-rules",
            "type": "quick_reference",
            "title": "Combat Quick Reference",
            "span": 1,
            "settings": {
                "source": "DM Screen",
                "category": "Combat",
                "sections": ["Cover", "Handling Mobs", "Improvising Damage"],
            },
        },
        {
            "id": "default-conditions",
            "type": "conditions",
            "title": "Conditions",
            "span": 1,
            "settings": {"filter": ""},
        },
        {
            "id": "default-dice",
            "type": "dice",
            "title": "Dice",
            "span": 1,
            "settings": {},
        },
        {
            "id": "default-initiative",
            "type": "initiative",
            "title": "Initiative",
            "span": 2,
            "settings": {"campaign_id": None},
        },
        {
            "id": "default-campaign",
            "type": "campaign",
            "title": "Campaign",
            "span": 1,
            "settings": {"campaign_id": None},
        },
        {
            "id": "default-notes",
            "type": "notes",
            "title": "Session Notes",
            "span": 1,
            "settings": {"text": ""},
        },
    ],
}


def _screen_default_config():
    return json.loads(json.dumps(DEFAULT_SCREEN_CONFIG))


def _screen_owned_campaign(conn, user_id, value):
    try:
        campaign_id = int(value)
    except (TypeError, ValueError):
        return None
    if campaign_id <= 0:
        return None
    row = conn.execute(
        "SELECT id FROM campaigns WHERE id = ? AND user_id = ?", (campaign_id, user_id)
    ).fetchone()
    return campaign_id if row else None


def _normalize_screen_settings(wtype, settings, user_id, conn):
    if not isinstance(settings, dict):
        settings = {}

    if wtype == "quick_reference":
        source = str(settings.get("source") or "DM Screen")[:80]
        category = str(settings.get("category") or "")[:100]
        raw_sections = settings.get("sections")
        if not isinstance(raw_sections, list):
            raw_sections = []
        sections = []
        for name in raw_sections[:20]:
            if isinstance(name, str) and name.strip():
                sections.append(name.strip()[:140])
        return {"source": source, "category": category, "sections": sections}

    if wtype == "pinned_reference":
        items = []
        raw_items = settings.get("items")
        if not isinstance(raw_items, list):
            raw_items = []
        seen = set()
        for item in raw_items[:40]:
            if not isinstance(item, dict):
                continue
            entity_type = item.get("entity_type")
            if entity_type not in ENTITY_TABLES:
                continue
            try:
                entity_id = int(item.get("entity_id"))
            except (TypeError, ValueError):
                continue
            if entity_id <= 0:
                continue
            key = (entity_type, entity_id)
            if key in seen:
                continue
            seen.add(key)
            items.append({"entity_type": entity_type, "entity_id": entity_id})
        return {"items": items}

    if wtype == "conditions":
        return {"filter": str(settings.get("filter") or "")[:120]}

    if wtype == "initiative":
        return {"campaign_id": _screen_owned_campaign(conn, user_id, settings.get("campaign_id"))}

    if wtype == "random_table":
        kind = settings.get("kind")
        if kind not in ("table", "names"):
            kind = "table"
        try:
            ref_id = int(settings.get("ref_id") or 0)
        except (TypeError, ValueError):
            ref_id = 0
        return {
            "kind": kind,
            "ref_id": ref_id if ref_id > 0 else None,
            "option": str(settings.get("option") or "")[:120],
        }

    if wtype == "campaign":
        return {"campaign_id": _screen_owned_campaign(conn, user_id, settings.get("campaign_id"))}

    if wtype == "notes":
        text = settings.get("text")
        if not isinstance(text, str):
            text = ""
        return {"text": text[:20000]}

    return {}


def normalize_screen_config(raw, user_id, conn):
    """Return a validated, bounded screen configuration."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            raw = {}
    if not isinstance(raw, dict):
        raw = {}

    raw_widgets = raw.get("widgets")
    if not isinstance(raw_widgets, list):
        raw_widgets = []

    widgets = []
    seen_ids = set()
    for item in raw_widgets[:60]:
        if not isinstance(item, dict):
            continue
        wtype = item.get("type")
        if wtype not in SCREEN_WIDGET_TYPES:
            continue
        widget_id = re.sub(r"[^A-Za-z0-9_-]", "", str(item.get("id") or ""))[:64]
        if not widget_id or widget_id in seen_ids:
            widget_id = uuid.uuid4().hex[:12]
        seen_ids.add(widget_id)

        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            title = SCREEN_WIDGET_TYPES[wtype]["default_title"]
        title = title.strip()[:90]

        try:
            span = int(item.get("span") or 1)
        except (TypeError, ValueError):
            span = 1
        if span not in (1, 2, 3):
            span = 1

        widgets.append({
            "id": widget_id,
            "type": wtype,
            "title": title,
            "span": span,
            "settings": _normalize_screen_settings(wtype, item.get("settings"), user_id, conn),
        })

    return {"version": 1, "widgets": widgets}


def ensure_screen(user_id, conn):
    row = conn.execute(
        "SELECT * FROM dm_screens WHERE user_id = ? ORDER BY updated_at DESC, id DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    if row:
        return row
    conn.execute(
        "INSERT INTO dm_screens (user_id, name, config) VALUES (?, ?, ?)",
        (user_id, "My Screen", json.dumps(_screen_default_config(), ensure_ascii=False)),
    )
    conn.commit()
    return conn.execute(
        "SELECT * FROM dm_screens WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,)
    ).fetchone()


def _reference_summary(ref_conn, entity_type, entity_id):
    if entity_type not in ENTITY_TABLES:
        return None
    try:
        row = ref_conn.execute(
            f'SELECT * FROM "{entity_type}" WHERE id = ?', (entity_id,)
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    if not row:
        return None

    keys = row.keys()
    label = ENTITY_TABLES.get(entity_type, entity_type)
    name = row["name"]
    source = row["source"] if "source" in keys else ""
    subtitle = ""
    meta = []

    if entity_type == "monster":
        subtitle = " · ".join(
            part for part in (
                f"CR {row['cr']}" if row["cr"] else "",
                row["type_name"] or "",
                row["size"] or "",
            ) if part
        )
        if row["ac"]:
            meta.append({"label": "AC", "value": row["ac"]})
        if row["hp_average"]:
            meta.append({"label": "HP", "value": row["hp_average"]})
    elif entity_type == "spell":
        level = row["level"]
        school = row["school_code"]
        try:
            school_row = ref_conn.execute(
                "SELECT name FROM school WHERE code = ?", (school,)
            ).fetchone()
            if school_row:
                school = school_row["name"]
        except sqlite3.OperationalError:
            pass
        subtitle = ("Cantrip" if level == 0 else f"{level}-level")
        if school:
            subtitle += f" {school}"
    elif entity_type in ("item", "baseitem"):
        subtitle = " · ".join(str(part) for part in (row["rarity"], row["type_code"]) if part)
    elif entity_type == "feat":
        subtitle = row["category"] or ""
    elif entity_type == "condition_entry":
        subtitle = "Condition"
    elif entity_type == "subclass":
        subtitle = row["class_name"] or ""
    elif entity_type == "subrace":
        subtitle = f"Subrace · {row['race_name']}" if row["race_name"] else "Subrace"
    elif entity_type == "class_entry":
        subtitle = "Class"
    elif entity_type == "race":
        subtitle = "Race"
    else:
        subtitle = label

    return {
        "name": name,
        "label": label,
        "subtitle": subtitle,
        "source": source,
        "meta": meta,
        "url": f"/reference/{entity_type}/{entity_id}",
    }


def _quick_reference_data(ref_conn, settings):
    if ref_conn is None:
        return {"available": False, "sections": []}
    try:
        rows = ref_conn.execute(
            """SELECT name, data FROM dm_ref_section
               WHERE source = ? AND category = ?
               ORDER BY sort_order, name""",
            (settings.get("source") or "DM Screen", settings.get("category") or ""),
        ).fetchall()
    except sqlite3.OperationalError:
        return {"available": False, "sections": []}

    by_name = {row["name"]: row for row in rows}
    selected = settings.get("sections") or [row["name"] for row in rows]
    rendered = []
    for name in selected:
        row = by_name.get(name)
        if not row:
            continue
        section = from_json(row["data"])
        try:
            html = render_entries(section.get("entries", []), ref_conn)
        except Exception:
            html = ""
        rendered.append({"name": name, "html": html})
    return {"available": True, "sections": rendered}


def _conditions_data(ref_conn):
    if ref_conn is None:
        return {"available": False, "conditions": []}
    try:
        rows = ref_conn.execute(
            "SELECT id, name, source, data FROM condition_entry ORDER BY name"
        ).fetchall()
    except sqlite3.OperationalError:
        return {"available": False, "conditions": []}

    conditions = []
    for row in rows:
        data = from_json(row["data"])
        try:
            html = render_entries(data.get("entries", []), ref_conn)
        except Exception:
            html = ""
        conditions.append({
            "id": row["id"],
            "name": row["name"],
            "source": row["source"],
            "html": html,
        })
    return {"available": True, "conditions": conditions}


def _pinned_reference_data(ref_conn, settings):
    if ref_conn is None:
        return {"available": False, "items": []}
    items = []
    for spec in settings.get("items", []):
        summary = _reference_summary(ref_conn, spec["entity_type"], spec["entity_id"])
        if summary:
            items.append(summary)
    return {"available": True, "items": items}


def _random_table_data(ref_conn, settings):
    if ref_conn is None or not settings.get("ref_id"):
        return {"available": ref_conn is not None, "kind": settings.get("kind", "table"), "rows": [], "options": []}
    kind = settings.get("kind", "table")
    table = "table_entry" if kind == "table" else "name_table"
    try:
        row = ref_conn.execute(
            f'SELECT name, source, data FROM "{table}" WHERE id = ?',
            (settings["ref_id"],),
        ).fetchone()
    except sqlite3.OperationalError:
        return {"available": False, "kind": kind, "rows": [], "options": []}
    if not row:
        return {"available": True, "kind": kind, "missing": True, "rows": [], "options": []}

    data = from_json(row["data"])
    result = {
        "available": True,
        "kind": kind,
        "name": row["name"],
        "source": row["source"],
        "labels": data.get("colLabels") or [],
        "rows": data.get("rows") or [],
        "options": data.get("tables") or [],
    }
    return result


def _campaign_widget_data(conn, user_id, settings):
    campaign = None
    campaign_id = settings.get("campaign_id")
    if campaign_id:
        campaign = conn.execute(
            "SELECT * FROM campaigns WHERE id = ? AND user_id = ?", (campaign_id, user_id)
        ).fetchone()
    if not campaign:
        campaign = conn.execute(
            "SELECT * FROM campaigns WHERE user_id = ? ORDER BY updated_at DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    if not campaign:
        return {"campaign": None, "npcs": [], "sessions": [], "maps": []}

    cid = campaign["id"]
    npcs = conn.execute(
        "SELECT id, name FROM npcs WHERE user_id = ? AND campaign_id = ? ORDER BY name LIMIT 8",
        (user_id, cid),
    ).fetchall()
    sessions = conn.execute(
        "SELECT id, title, date FROM sessions_tbl WHERE campaign_id = ? ORDER BY date DESC, id DESC LIMIT 3",
        (cid,),
    ).fetchall()
    maps = conn.execute(
        "SELECT id, name FROM maps WHERE campaign_id = ? ORDER BY updated_at DESC LIMIT 4",
        (cid,),
    ).fetchall()
    return {
        "campaign": dict(campaign),
        "npcs": [dict(r) for r in npcs],
        "sessions": [dict(r) for r in sessions],
        "maps": [dict(r) for r in maps],
    }


def build_screen_widget_views(config, user_id, conn):
    ref_conn = get_ref_db() if REF_DB_PATH.exists() else None
    views = []
    try:
        for widget in config["widgets"]:
            wtype = widget["type"]
            settings = widget["settings"]
            if wtype == "quick_reference":
                data = _quick_reference_data(ref_conn, settings)
            elif wtype == "conditions":
                data = _conditions_data(ref_conn)
            elif wtype == "pinned_reference":
                data = _pinned_reference_data(ref_conn, settings)
            elif wtype == "random_table":
                data = _random_table_data(ref_conn, settings)
            elif wtype == "campaign":
                data = _campaign_widget_data(conn, user_id, settings)
            elif wtype == "notes":
                data = {"text": settings.get("text", "")}
            else:
                data = {}
            views.append({**widget, "data": data})
    finally:
        if ref_conn is not None:
            ref_conn.close()
    return views


def _screen_reference_catalog():
    if not REF_DB_PATH.exists():
        return {"quick_reference": [], "tables": []}
    conn = get_ref_db()
    try:
        quick_reference = []
        try:
            quick_reference = [
                dict(r) for r in conn.execute(
                    """SELECT source, category, name FROM dm_ref_section
                       ORDER BY source, category, sort_order, name"""
                )
            ]
        except sqlite3.OperationalError:
            pass

        tables = []
        try:
            for r in conn.execute(
                "SELECT id, name, source, caption FROM table_entry ORDER BY name"
            ):
                tables.append({
                    "id": r["id"], "name": r["name"], "source": r["source"],
                    "caption": r["caption"], "kind": "table",
                })
        except sqlite3.OperationalError:
            pass
        try:
            for r in conn.execute("SELECT id, name, source FROM name_table ORDER BY name"):
                tables.append({
                    "id": r["id"], "name": r["name"], "source": r["source"],
                    "caption": None, "kind": "names",
                })
        except sqlite3.OperationalError:
            pass
    finally:
        conn.close()
    return {"quick_reference": quick_reference, "tables": tables}


def build_screen_context(request, user_id):
    conn = get_db()
    try:
        row = ensure_screen(user_id, conn)
        config = normalize_screen_config(from_json(row["config"]), user_id, conn)
        serialized = json.dumps(config, ensure_ascii=False)
        if serialized != row["config"]:
            conn.execute(
                "UPDATE dm_screens SET config = ?, updated_at = datetime('now') WHERE id = ?",
                (serialized, row["id"]),
            )
            conn.commit()
        campaigns = [
            dict(r) for r in conn.execute(
                "SELECT id, name, world FROM campaigns WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            )
        ]
        widgets = build_screen_widget_views(config, user_id, conn)
        screen_id = row["id"]
    finally:
        conn.close()

    catalog = _screen_reference_catalog()
    return {
        "request": request,
        "screen_id": screen_id,
        "config": config,
        "widgets": widgets,
        "campaigns": campaigns,
        "widget_types": SCREEN_WIDGET_TYPES,
        "quick_ref_catalog": catalog["quick_reference"],
        "table_catalog": catalog["tables"],
        "username": request.session.get("username"),
    }


@app.get("/screen")
def screen_page(request: Request):
    user_id = require_auth(request)
    return templates.TemplateResponse(request, "screen.html", build_screen_context(request, user_id))


@app.get("/screen/board")
def screen_board(request: Request):
    user_id = require_auth(request)
    return templates.TemplateResponse(
        request, "screen/_board.html", build_screen_context(request, user_id)
    )


@app.post("/screen/config")
async def screen_save_config(request: Request):
    user_id = require_auth(request)
    length = request.headers.get("content-length")
    if length:
        try:
            if int(length) > 2_000_000:
                raise HTTPException(status_code=413)
        except ValueError:
            pass
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid config")
    raw = payload.get("config", payload)

    conn = get_db()
    try:
        row = ensure_screen(user_id, conn)
        config = normalize_screen_config(raw, user_id, conn)
        conn.execute(
            "UPDATE dm_screens SET config = ?, updated_at = datetime('now') WHERE id = ? AND user_id = ?",
            (json.dumps(config, ensure_ascii=False), row["id"], user_id),
        )
        conn.commit()
    finally:
        conn.close()
    return JSONResponse({"ok": True, "config": config})


@app.post("/screen/reset")
def screen_reset(request: Request):
    user_id = require_auth(request)
    conn = get_db()
    try:
        row = ensure_screen(user_id, conn)
        config = normalize_screen_config(_screen_default_config(), user_id, conn)
        conn.execute(
            "UPDATE dm_screens SET config = ?, updated_at = datetime('now') WHERE id = ? AND user_id = ?",
            (json.dumps(config, ensure_ascii=False), row["id"], user_id),
        )
        conn.commit()
    finally:
        conn.close()
    return JSONResponse({"ok": True, "config": config})


# ===================== CAMPAIGNS =====================

@app.get("/campaigns")
def campaigns_list(request: Request):
    user_id = require_auth(request)
    conn = get_db()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY updated_at DESC", (user_id,)).fetchall()
    conn.close()
    active = campaigns[0] if campaigns else None
    return templates.TemplateResponse(request, "campaigns.html", {
        "request": request, "campaigns": campaigns,
        "active_campaign": active,
        "active_id": active["id"] if active else None,
        "username": request.session.get("username")
    })


@app.get("/campaigns/panel/{campaign_id}")
def campaigns_panel(request: Request, campaign_id: int):
    user_id = require_auth(request)
    conn = get_db()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY updated_at DESC", (user_id,)).fetchall()
    c = conn.execute("SELECT * FROM campaigns WHERE id=? AND user_id=?", (campaign_id, user_id)).fetchone()
    conn.close()
    if not c:
        if is_htmx(request):
            return respond(request, "campaigns/_deleted.html", {"request": request})
        raise HTTPException(status_code=404)
    if is_htmx(request):
        return respond(request, "campaigns/_panel.html", {"request": request, "campaign": c})
    return templates.TemplateResponse(request, "campaigns.html", {
        "request": request, "campaigns": campaigns,
        "active_campaign": c,
        "active_id": c["id"],
        "username": request.session.get("username")
    })


@app.get("/campaigns/new")
def campaigns_new_panel(request: Request):
    require_auth(request)
    if is_htmx(request):
        return respond(request, "campaigns/_panel_new.html", {"request": request})
    return RedirectResponse(url="/campaigns", status_code=303)


@app.get("/campaigns/sidebar")
def campaigns_sidebar(request: Request):
    user_id = require_auth(request)
    conn = get_db()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY updated_at DESC", (user_id,)).fetchall()
    conn.close()
    if is_htmx(request):
        return respond(request, "campaigns/_sidebar.html", {"request": request, "campaigns": campaigns, "active_id": None})
    return RedirectResponse(url="/campaigns", status_code=303)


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
    cur = conn.execute(
        "INSERT INTO campaigns (user_id, name, world, description, plot_threads, tags) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, name, world, description, plot_threads, tags)
    )
    conn.commit()
    c = conn.execute("SELECT * FROM campaigns WHERE id=?", (cur.lastrowid,)).fetchone()
    conn.close()
    flash(request, f'Campaign "{name}" created')
    if is_htmx(request):
        return respond(request, "campaigns/_panel.html", {"request": request, "campaign": c}, triggers=["refreshCampaigns"])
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
    c = conn.execute("SELECT * FROM campaigns WHERE id=? AND user_id=?", (campaign_id, user_id)).fetchone()
    conn.close()
    flash(request, f'Campaign "{name}" updated')
    if is_htmx(request):
        return respond(request, "campaigns/_panel.html", {"request": request, "campaign": c}, triggers=["refreshCampaigns"])
    return RedirectResponse(url="/campaigns", status_code=303)


@app.post("/campaigns/{campaign_id}/clone")
def campaigns_clone(request: Request, campaign_id: int):
    user_id = require_auth(request)
    conn = get_db()
    c = conn.execute("SELECT * FROM campaigns WHERE id=? AND user_id=?", (campaign_id, user_id)).fetchone()
    if not c:
        conn.close()
        raise HTTPException(status_code=404)
    cur = conn.execute(
        "INSERT INTO campaigns (user_id, name, world, description, plot_threads, tags) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, f"{c['name']} (Copy)", c["world"], c["description"], c["plot_threads"], c["tags"])
    )
    conn.commit()
    clone = conn.execute("SELECT * FROM campaigns WHERE id=?", (cur.lastrowid,)).fetchone()
    conn.close()
    flash(request, f'Campaign "{c["name"]}" cloned')
    if is_htmx(request):
        return respond(request, "campaigns/_panel.html", {"request": request, "campaign": clone}, triggers=["refreshCampaigns"])
    return RedirectResponse(url="/campaigns", status_code=303)


@app.post("/campaigns/{campaign_id}/delete")
def campaigns_delete(request: Request, campaign_id: int):
    user_id = require_auth(request)
    conn = get_db()
    conn.execute("DELETE FROM campaigns WHERE id=? AND user_id=?", (campaign_id, user_id))
    conn.commit()
    conn.close()
    flash(request, "Campaign deleted")
    if is_htmx(request):
        return respond(request, "campaigns/_deleted.html", {"request": request}, triggers=["refreshCampaigns"])
    return RedirectResponse(url="/campaigns", status_code=303)


# ===================== NPCS =====================

def npc_rows(user_id: int, campaign_id: int = None):
    conn = get_db()
    if campaign_id is not None:
        npcs = conn.execute(
            """SELECT npcs.*, campaigns.name as campaign_name FROM npcs
            LEFT JOIN campaigns ON npcs.campaign_id = campaigns.id
            WHERE npcs.user_id = ? AND npcs.campaign_id = ? ORDER BY npcs.updated_at DESC""", (user_id, campaign_id)
        ).fetchall()
    else:
        npcs = conn.execute(
            """SELECT npcs.*, campaigns.name as campaign_name FROM npcs
            LEFT JOIN campaigns ON npcs.campaign_id = campaigns.id
            WHERE npcs.user_id = ? ORDER BY npcs.updated_at DESC""", (user_id,)
        ).fetchall()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    conn.close()
    return npcs, campaigns


def npc_rows_unlinked(user_id: int):
    conn = get_db()
    npcs = conn.execute(
        """SELECT npcs.*, campaigns.name as campaign_name FROM npcs
        LEFT JOIN campaigns ON npcs.campaign_id = campaigns.id
        WHERE npcs.user_id = ? AND npcs.campaign_id IS NULL ORDER BY npcs.updated_at DESC""", (user_id,)
    ).fetchall()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    conn.close()
    return npcs, campaigns


@app.get("/npcs")
def npcs_list(request: Request):
    user_id = require_auth(request)
    npcs, campaigns = npc_rows(user_id)
    active = npcs[0] if npcs else None
    return templates.TemplateResponse(request, "npcs.html", {
        "request": request, "npcs": npcs, "campaigns": campaigns,
        "active_npc": active,
        "active_id": active["id"] if active else None,
        "filter_campaign": "",
        "username": request.session.get("username")
    })


@app.get("/npcs/panel/{npc_id}")
def npcs_panel(request: Request, npc_id: int):
    user_id = require_auth(request)
    conn = get_db()
    npcs, campaigns = npc_rows(user_id)
    n = conn.execute(
        """SELECT npcs.*, campaigns.name as campaign_name FROM npcs
        LEFT JOIN campaigns ON npcs.campaign_id = campaigns.id
        WHERE npcs.id=? AND npcs.user_id=?""", (npc_id, user_id)
    ).fetchone()
    conn.close()
    if not n:
        if is_htmx(request):
            return respond(request, "npcs/_deleted.html", {"request": request})
        raise HTTPException(status_code=404)
    if is_htmx(request):
        return respond(request, "npcs/_panel.html", {"request": request, "npc": n, "campaigns": campaigns})
    return templates.TemplateResponse(request, "npcs.html", {
        "request": request, "npcs": npcs, "campaigns": campaigns,
        "active_npc": n, "active_id": n["id"], "filter_campaign": "",
        "username": request.session.get("username")
    })


@app.get("/npcs/new")
def npcs_new_panel(request: Request):
    user_id = require_auth(request)
    _, campaigns = npc_rows(user_id)
    if is_htmx(request):
        return respond(request, "npcs/_panel_new.html", {"request": request, "campaigns": campaigns})
    return RedirectResponse(url="/npcs", status_code=303)


@app.get("/npcs/sidebar")
def npcs_sidebar(request: Request, campaign: str = ""):
    user_id = require_auth(request)
    if campaign == "0":
        npcs, campaigns = npc_rows_unlinked(user_id)
    elif campaign.isdigit():
        npcs, campaigns = npc_rows(user_id, int(campaign))
    else:
        npcs, campaigns = npc_rows(user_id)
    if is_htmx(request):
        return respond(request, "npcs/_sidebar.html", {
            "request": request, "npcs": npcs, "campaigns": campaigns,
            "active_id": None, "filter_campaign": campaign})
    return RedirectResponse(url="/npcs", status_code=303)


def npc_stats_json(request: Request):
    return json.dumps({
        "hp": request.form.get("stat_hp", 10),
        "ac": request.form.get("stat_ac", 10),
        "str": request.form.get("stat_str", 10),
        "dex": request.form.get("stat_dex", 10),
        "con": request.form.get("stat_con", 10),
        "int": request.form.get("stat_int", 10),
        "wis": request.form.get("stat_wis", 10),
        "cha": request.form.get("stat_cha", 10),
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
    cur = conn.execute(
        "INSERT INTO npcs (user_id, campaign_id, name, stats, description, backstory) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, cid, name, stats, description, backstory)
    )
    conn.commit()
    n = conn.execute(
        """SELECT npcs.*, campaigns.name as campaign_name FROM npcs
        LEFT JOIN campaigns ON npcs.campaign_id = campaigns.id
        WHERE npcs.id=?""", (cur.lastrowid,)
    ).fetchone()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    conn.close()
    flash(request, f'NPC "{name}" created')
    if is_htmx(request):
        return respond(request, "npcs/_panel.html", {"request": request, "npc": n, "campaigns": campaigns}, triggers=["refreshNpcs"])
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
    n = conn.execute(
        """SELECT npcs.*, campaigns.name as campaign_name FROM npcs
        LEFT JOIN campaigns ON npcs.campaign_id = campaigns.id
        WHERE npcs.id=?""", (npc_id,)
    ).fetchone()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    conn.close()
    flash(request, f'NPC "{name}" updated')
    if is_htmx(request):
        return respond(request, "npcs/_panel.html", {"request": request, "npc": n, "campaigns": campaigns}, triggers=["refreshNpcs"])
    return RedirectResponse(url="/npcs", status_code=303)


@app.post("/npcs/{npc_id}/delete")
def npcs_delete(request: Request, npc_id: int):
    user_id = require_auth(request)
    conn = get_db()
    conn.execute("DELETE FROM npcs WHERE id=? AND user_id=?", (npc_id, user_id))
    conn.commit()
    conn.close()
    flash(request, "NPC deleted")
    if is_htmx(request):
        return respond(request, "npcs/_deleted.html", {"request": request}, triggers=["refreshNpcs"])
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

def session_rows(user_id: int):
    conn = get_db()
    sessions = conn.execute(
        """SELECT sessions_tbl.*, campaigns.name as campaign_name FROM sessions_tbl
        JOIN campaigns ON sessions_tbl.campaign_id = campaigns.id
        WHERE campaigns.user_id = ? ORDER BY sessions_tbl.date DESC""", (user_id,)
    ).fetchall()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    conn.close()
    return sessions, campaigns


@app.get("/sessions")
def sessions_list(request: Request):
    user_id = require_auth(request)
    sessions, campaigns = session_rows(user_id)
    return templates.TemplateResponse(request, "sessions.html", {
        "request": request, "sessions": sessions, "campaigns": campaigns,
        "username": request.session.get("username")
    })


@app.get("/sessions/list")
def sessions_list_fragment(request: Request):
    user_id = require_auth(request)
    sessions, campaigns = session_rows(user_id)
    if is_htmx(request):
        return respond(request, "sessions/_list.html", {"request": request, "sessions": sessions, "campaigns": campaigns})
    return RedirectResponse(url="/sessions", status_code=303)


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
    if is_htmx(request):
        sessions, campaigns = session_rows(user_id)
        return respond(request, "sessions/_list.html", {"request": request, "sessions": sessions, "campaigns": campaigns}, triggers=["refreshSessions"])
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
    s = conn.execute(
        """SELECT sessions_tbl.*, campaigns.name as campaign_name FROM sessions_tbl
        JOIN campaigns ON sessions_tbl.campaign_id = campaigns.id
        WHERE sessions_tbl.id=?""", (session_id,)
    ).fetchone()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    conn.close()
    flash(request, f'Session "{title}" updated')
    if is_htmx(request):
        return respond(request, "sessions/_card.html", {"request": request, "s": s, "campaigns": campaigns})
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
    if is_htmx(request):
        sessions, campaigns = session_rows(user_id)
        return respond(request, "sessions/_list.html", {"request": request, "sessions": sessions, "campaigns": campaigns}, triggers=["refreshSessions"])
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


def search_reference(conn, q: str = "", entity_type: str = "", limit: int = 25):
    """Full-text search over the 5e reference index.

    Returns (query, total, results). `results` is capped at `limit` entries and
    optionally narrowed to a single entity_type slug.
    """
    q = (q or "").strip()
    tokens = re.findall(r"[a-z0-9]+", q.lower()) if len(q) >= 2 else []
    if not tokens:
        return q, 0, []

    def to_result(r):
        return {
            "entity_type": r["entity_type"],
            "entity_id": r["entity_id"],
            "name": r["name"],
            "source": r["source"],
            "label": ENTITY_TABLES.get(r["entity_type"], r["entity_type"]),
            "subtitle": r["subtitle"],
            "url": f"/reference/{r['entity_type']}/{r['entity_id']}",
        }

    merged = {}
    # 1) Name matches first: ordered substring catches compound names ("fire bal" -> Fireball)
    if len(tokens) > 1:
        name_like = "%" + "%".join(tokens) + "%"
        for r in conn.execute(
            "SELECT entity_type, entity_id, name, source, subtitle FROM fts_search WHERE LOWER(name) LIKE ?",
            (name_like,),
        ):
            key = (r["entity_type"], r["entity_id"])
            if key not in merged:
                merged[key] = to_result(r)
    # 2) FTS prefix match for content and remaining name matches
    match = " AND ".join(f'"{t}"*' for t in tokens)
    fetch_limit = limit * 4 if entity_type else limit
    try:
        rows = conn.execute(
            """SELECT entity_type, entity_id, name, source, subtitle,
                      bm25(fts_search, 0.1, 1.0, 10.0, 2.0, 1.0, 0.3) AS rank
               FROM fts_search WHERE fts_search MATCH ? ORDER BY rank LIMIT ?""",
            (match, fetch_limit),
        ).fetchall()
    except sqlite3.OperationalError:
        return q, 0, []
    for r in rows:
        key = (r["entity_type"], r["entity_id"])
        if key not in merged:
            merged[key] = to_result(r)

    if entity_type:
        merged = {k: v for k, v in merged.items() if v["entity_type"] == entity_type}
    results = list(merged.values())[:limit]
    return q, len(merged), results


@app.get("/api/search")
def api_search(request: Request, q: str = "", type: str = ""):
    require_auth(request)
    conn = get_ref_db()
    try:
        q, total, results = search_reference(conn, q, entity_type=type, limit=25)
    finally:
        conn.close()
    return JSONResponse({"query": q, "type": type, "total": total, "results": results})


@app.get("/reference/search")
def reference_search(request: Request, q: str = "", type: str = ""):
    require_auth(request)
    if type not in ENTITY_TABLES:
        type = ""
    conn = get_ref_db()
    try:
        q, total, results = search_reference(conn, q, entity_type=type, limit=100)
    finally:
        conn.close()
    chips = sorted(ENTITY_TABLES.items(), key=lambda kv: kv[1].lower())
    return templates.TemplateResponse(request, "reference_search.html", {
        "request": request,
        "query": q,
        "type": type,
        "type_label": ENTITY_TABLES.get(type, type),
        "total": total,
        "results": results,
        "chips": chips,
        "username": request.session.get("username"),
    })


# ===================== 5e.tools REFERENCE DETAIL PAGES =====================

def _fetch_reference_row(entity_type: str, entity_id: int):
    if entity_type not in ENTITY_TABLES:
        raise HTTPException(status_code=404)
    conn = get_ref_db()
    row = conn.execute(f'SELECT * FROM "{entity_type}" WHERE id = ?', (entity_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404)
    data = from_json(row["data"]) if "data" in row.keys() else {}
    row = dict(row)
    return conn, row, data


@app.get("/reference/{entity_type}/{entity_id}")
def reference_detail(request: Request, entity_type: str, entity_id: int):
    conn, row, data = _fetch_reference_row(entity_type, entity_id)
    label = ENTITY_TABLES.get(entity_type, entity_type)
    ctx = {
        "request": request,
        "entity_type": entity_type,
        "label": label,
        "row": row,
        "data": data,
        "username": request.session.get("username") if request.session.get("user_id") else None,
        "render_entries": lambda blocks: render_entries(blocks, conn),
    }

    if entity_type == "monster":
        traits_html = render_named_sections(data.get("trait"), conn)
        actions_html = render_named_sections(data.get("action"), conn)
        reactions_html = render_named_sections(data.get("reaction"), conn)
        legendary_html = render_named_sections(data.get("legendary"), conn)
        lair_html = render_named_sections(data.get("lair"), conn)
        spellcasting_html = render_monster_spellcasting(data.get("spellcasting", []), conn)
        ctx.update({
            "traits_html": traits_html, "actions_html": actions_html,
            "reactions_html": reactions_html, "legendary_html": legendary_html,
            "lair_html": lair_html, "spellcasting_html": spellcasting_html,
            "meta_saves": ability_dict_str(data.get("save")),
            "meta_skills": ability_dict_str(data.get("skill")),
            "meta_speed": speed_str(data.get("speed")),
            "meta_resist": flatten_items(data.get("resist")),
            "meta_immune": flatten_items(data.get("immune")),
            "meta_vulnerable": flatten_items(data.get("vulnerable")),
            "meta_cond_immune": flatten_items(data.get("conditionImmune")),
            "meta_senses": ", ".join(data.get("senses", [])) if data.get("senses") else None,
            "meta_languages": ", ".join(data.get("languages", [])) if data.get("languages") else None,
        })
        template = "reference_monster.html"
    elif entity_type == "spell":
        classes = conn.execute(
            "SELECT class_name FROM spell_class WHERE spell_name = ? AND spell_source = ? ORDER BY class_name",
            (row["name"], row["source"]),
        ).fetchall()
        ctx["classes"] = [c["class_name"] for c in classes]
        school = conn.execute("SELECT name FROM school WHERE code = ?", (row["school_code"],)).fetchone()
        ctx["school_name"] = school["name"] if school else row["school_code"]
        template = "reference_spell.html"
    elif entity_type in ("item", "baseitem"):
        template = "reference_item.html"
    elif entity_type in ("feat",):
        template = "reference_feat.html"
    elif entity_type in ("race", "subrace"):
        template = "reference_race.html"
    elif entity_type in ("class_entry", "subclass"):
        template = "reference_class.html"
    elif entity_type in ("object_entry",):
        ctx["actions_html"] = render_named_sections(data.get("actionEntries"), conn)
        template = "reference_object.html"
    else:
        extra_cols = {k: row[k] for k in row.keys() if k not in ("id", "name", "source", "data") and row[k] is not None}
        ctx["extra_cols"] = extra_cols
        template = "reference_generic.html"

    resp = templates.TemplateResponse(request, template, ctx)
    _ = resp.body  # force render while the DB connection is still open
    conn.close()
    return resp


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


def maps_context(user_id: int, campaign_id: int = None):
    conn = get_db()
    campaigns = conn.execute("SELECT * FROM campaigns WHERE user_id = ? ORDER BY name", (user_id,)).fetchall()
    maps = []
    if campaign_id:
        maps = conn.execute(
            "SELECT * FROM maps WHERE campaign_id = ? AND campaign_id IN (SELECT id FROM campaigns WHERE user_id = ?) ORDER BY updated_at DESC",
            (campaign_id, user_id)
        ).fetchall()
    conn.close()
    return campaigns, maps


@app.get("/maps")
def maps_list(request: Request, campaign_id: int = None):
    user_id = require_auth(request)
    campaigns, maps = maps_context(user_id, campaign_id)
    if is_htmx(request):
        return respond(request, "maps/_content.html", {
            "request": request, "campaigns": campaigns, "maps": maps,
            "selected_campaign_id": campaign_id,
        })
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
        if is_htmx(request):
            campaigns, maps = maps_context(user_id, campaign_id)
            return respond(request, "maps/_content.html", {
                "request": request, "campaigns": campaigns, "maps": maps, "selected_campaign_id": campaign_id})
        return RedirectResponse(url="/maps", status_code=303)

    contents = file.file.read()

    dims = validate_image_size(contents)
    if dims is None:
        flash(request, f"Image too large. Max {MAX_IMAGE_DIM}x{MAX_IMAGE_DIM}px", "error")
        if is_htmx(request):
            campaigns, maps = maps_context(user_id, campaign_id)
            return respond(request, "maps/_content.html", {
                "request": request, "campaigns": campaigns, "maps": maps, "selected_campaign_id": campaign_id})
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
        if is_htmx(request):
            campaigns, maps = maps_context(user_id, campaign_id)
            return respond(request, "maps/_content.html", {
                "request": request, "campaigns": campaigns, "maps": maps, "selected_campaign_id": campaign_id})
        return RedirectResponse(url="/maps", status_code=303)

    conn.execute(
        "INSERT INTO maps (campaign_id, name, image_path, grid_size, width, height) VALUES (?, ?, ?, ?, ?, ?)",
        (campaign_id, name, f"static/uploads/{unique_name}", grid_size, w, h)
    )
    conn.commit()
    conn.close()
    flash(request, f'Map "{name}" created')
    if is_htmx(request):
        campaigns, maps = maps_context(user_id, campaign_id)
        return respond(request, "maps/_content.html", {
            "request": request, "campaigns": campaigns, "maps": maps, "selected_campaign_id": campaign_id})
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
    m = conn.execute("SELECT * FROM maps WHERE id=?", (map_id,)).fetchone()
    conn.close()
    flash(request, f'Map "{name}" updated')
    if is_htmx(request):
        return respond(request, "maps/_card.html", {"request": request, "m": m})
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
    campaign_id = m["campaign_id"]
    conn.execute("DELETE FROM maps WHERE id=?", (map_id,))
    conn.commit()
    conn.close()
    if image_path:
        try:
            os.remove(BASE_DIR / image_path)
        except OSError:
            pass
    flash(request, "Map deleted")
    if is_htmx(request):
        campaigns, maps = maps_context(user_id, campaign_id)
        return respond(request, "maps/_content.html", {
            "request": request, "campaigns": campaigns, "maps": maps, "selected_campaign_id": campaign_id})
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