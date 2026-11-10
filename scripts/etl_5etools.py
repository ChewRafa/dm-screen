"""
5e.tools → SQLite ETL Pipeline
Extracts all game data from 5e.tools JSON files into a normalized SQLite database.
"""
import json, sqlite3, os, sys, glob, re
from pathlib import Path
from datetime import datetime

DATA_DIR = Path(__file__).parent.parent / "data" / "5etools" / "data"
DB_PATH = Path(__file__).parent.parent / "data" / "5etools.db"


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=OFF")  # Disabled during bulk load; data integrity is guaranteed by the source JSONs
    conn.row_factory = sqlite3.Row
    return conn


def json_load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
-- ============================================================
-- 5e.tools SQLite Database Schema
-- ============================================================

-- Sources (books, adventures, etc.)
CREATE TABLE IF NOT EXISTS source (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    abbreviation TEXT  NOT NULL UNIQUE,
    name        TEXT  NOT NULL,
    year        INTEGER,
    author      TEXT,
    is_adventure INTEGER DEFAULT 0,
    url         TEXT,
    data        TEXT
);

-- Spell schools
CREATE TABLE IF NOT EXISTS school (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);

-- Monster types
CREATE TABLE IF NOT EXISTS monster_type (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

-- Item types
CREATE TABLE IF NOT EXISTS item_type (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);

-- Optional feature types
CREATE TABLE IF NOT EXISTS optional_feature_type (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);

-- Environments
CREATE TABLE IF NOT EXISTS environment (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

-- Alignments
CREATE TABLE IF NOT EXISTS alignment (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);

-- Races / Species
CREATE TABLE IF NOT EXISTS race (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    size        TEXT,
    speed       INTEGER,
    darkvision  INTEGER,
    lineage     TEXT,
    has_subraces INTEGER DEFAULT 0,
    data        TEXT,
    UNIQUE(name, source)
);

-- Subraces
CREATE TABLE IF NOT EXISTS subrace (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    race_name   TEXT NOT NULL,
    race_source TEXT NOT NULL REFERENCES source(abbreviation),
    data        TEXT,
    UNIQUE(name, source)
);

-- Classes
CREATE TABLE IF NOT EXISTS class_entry (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    source          TEXT NOT NULL REFERENCES source(abbreviation),
    edition         TEXT,
    hd_faces        INTEGER,
    primary_ability TEXT,
    spellcasting_ability TEXT,
    subclass_title  TEXT,
    data            TEXT,
    UNIQUE(name, source)
);

-- Subclasses
CREATE TABLE IF NOT EXISTS subclass (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    class_name  TEXT NOT NULL,
    class_source TEXT NOT NULL REFERENCES source(abbreviation),
    short_name  TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Spells
CREATE TABLE IF NOT EXISTS spell (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    source          TEXT NOT NULL REFERENCES source(abbreviation),
    level           INTEGER NOT NULL,
    school_code     TEXT NOT NULL REFERENCES school(code),
    ritual          INTEGER DEFAULT 0,
    concentration   INTEGER DEFAULT 0,
    time_number     INTEGER,
    time_unit       TEXT,
    range_type      TEXT,
    range_distance  INTEGER,
    components_v    INTEGER DEFAULT 0,
    components_s    INTEGER DEFAULT 0,
    components_m    TEXT,
    duration_type   TEXT,
    duration        TEXT,
    requires_attack INTEGER DEFAULT 0,
    requires_save   TEXT,
    damage_type     TEXT,
    heal           INTEGER DEFAULT 0,
    data            TEXT,
    UNIQUE(name, source, level)
);

-- Spell → Class associations
CREATE TABLE IF NOT EXISTS spell_class (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    spell_name  TEXT NOT NULL,
    spell_source TEXT NOT NULL,
    class_name  TEXT NOT NULL,
    UNIQUE(spell_name, spell_source, class_name)
);

-- Monsters / Creatures / NPCs
CREATE TABLE IF NOT EXISTS monster (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    source          TEXT NOT NULL REFERENCES source(abbreviation),
    size            TEXT,
    type_name       TEXT,
    alignment_code  TEXT,
    ac              INTEGER,
    hp_average      INTEGER,
    hp_formula      TEXT,
    speed_walk      INTEGER,
    speed_fly       INTEGER,
    speed_swim      INTEGER,
    speed_climb     INTEGER,
    speed_burrow    INTEGER,
    str             INTEGER,
    dex             INTEGER,
    con             INTEGER,
    int             INTEGER,
    wis             INTEGER,
    cha             INTEGER,
    cr              TEXT,
    passive         INTEGER,
    xp              INTEGER,
    data            TEXT,
    UNIQUE(name, source)
);

-- Monster → Environments
CREATE TABLE IF NOT EXISTS monster_environment (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    monster_name    TEXT NOT NULL,
    monster_source  TEXT NOT NULL,
    environment     TEXT NOT NULL,
    UNIQUE(monster_name, monster_source, environment)
);

-- Monster → Spells
CREATE TABLE IF NOT EXISTS monster_spell (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    monster_name    TEXT NOT NULL,
    monster_source  TEXT NOT NULL,
    spell_name      TEXT NOT NULL,
    spell_source    TEXT,
    usage_type      TEXT,
    UNIQUE(monster_name, monster_source, spell_name, usage_type)
);

-- Items (magic items)
CREATE TABLE IF NOT EXISTS item (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    source          TEXT NOT NULL REFERENCES source(abbreviation),
    type_code       TEXT REFERENCES item_type(code),
    rarity          TEXT,
    requires_attune INTEGER DEFAULT 0,
    attune_tags     TEXT,
    weight          REAL,
    value_cp        INTEGER,
    tier            TEXT,
    data            TEXT,
    UNIQUE(name, source)
);

-- Base items (mundane equipment)
CREATE TABLE IF NOT EXISTS baseitem (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    source          TEXT NOT NULL REFERENCES source(abbreviation),
    type_code       TEXT REFERENCES item_type(code),
    rarity          TEXT DEFAULT 'none',
    weight          REAL,
    value_cp        INTEGER,
    data            TEXT,
    UNIQUE(name, source)
);

-- Feats
CREATE TABLE IF NOT EXISTS feat (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    category    TEXT,
    prerequisite TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Backgrounds
CREATE TABLE IF NOT EXISTS background (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    edition     TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Optional Features (Eldritch Invocations, Fighting Styles, Maneuvers, etc.)
CREATE TABLE IF NOT EXISTS optional_feature (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    feature_type TEXT,
    prerequisite TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Conditions & Diseases
CREATE TABLE IF NOT EXISTS condition_entry (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    is_disease  INTEGER DEFAULT 0,
    data        TEXT,
    UNIQUE(name, source)
);

-- Deities
CREATE TABLE IF NOT EXISTS deity (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    pantheon    TEXT,
    alignment   TEXT,
    category    TEXT,
    domains     TEXT,
    province    TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Languages
CREATE TABLE IF NOT EXISTS language_entry (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    source          TEXT NOT NULL REFERENCES source(abbreviation),
    type            TEXT,
    script          TEXT,
    typical_speakers TEXT,
    data            TEXT,
    UNIQUE(name, source)
);

-- Actions
CREATE TABLE IF NOT EXISTS action_entry (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    time        TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Character Creation Options
CREATE TABLE IF NOT EXISTS char_option (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    option_type TEXT,
    prerequisite TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Psionics
CREATE TABLE IF NOT EXISTS psionic (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    type        TEXT,
    order_name  TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Objects
CREATE TABLE IF NOT EXISTS object_entry (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    object_type TEXT,
    size        TEXT,
    ac          INTEGER,
    hp          INTEGER,
    is_npc      INTEGER DEFAULT 0,
    data        TEXT,
    UNIQUE(name, source)
);

-- Vehicles
CREATE TABLE IF NOT EXISTS vehicle (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    source          TEXT NOT NULL REFERENCES source(abbreviation),
    vehicle_type    TEXT,
    size            TEXT,
    ac              INTEGER,
    hp              INTEGER,
    speed           TEXT,
    crew            INTEGER,
    passengers      INTEGER,
    data            TEXT,
    UNIQUE(name, source)
);

-- Traps & Hazards
CREATE TABLE IF NOT EXISTS trap_entry (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    trap_type   TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Rewards
CREATE TABLE IF NOT EXISTS reward (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    type        TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Cults & Boons
CREATE TABLE IF NOT EXISTS cult (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    type        TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Variant Rules
CREATE TABLE IF NOT EXISTS variant_rule (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    rule_type   TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Names tables
CREATE TABLE IF NOT EXISTS name_table (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    data        TEXT,
    UNIQUE(name, source)
);

-- Random Tables
CREATE TABLE IF NOT EXISTS table_entry (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    caption     TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Skills
CREATE TABLE IF NOT EXISTS skill (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    ability     TEXT,
    data        TEXT,
    UNIQUE(name, source)
);

-- Senses
CREATE TABLE IF NOT EXISTS sense (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    data        TEXT,
    UNIQUE(name, source)
);

-- Decks
CREATE TABLE IF NOT EXISTS deck (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    data        TEXT,
    UNIQUE(name, source)
);

-- Encounters
CREATE TABLE IF NOT EXISTS encounter (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    data        TEXT,
    UNIQUE(name, source)
);

-- Legendary Groups
CREATE TABLE IF NOT EXISTS legendary_group (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    source      TEXT NOT NULL REFERENCES source(abbreviation),
    data        TEXT,
    UNIQUE(name, source)
);

-- DM Screen / quick-reference rule sections
CREATE TABLE IF NOT EXISTS dm_ref_section (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source      TEXT NOT NULL DEFAULT 'DM Screen',
    category    TEXT NOT NULL,
    name        TEXT NOT NULL,
    data        TEXT NOT NULL,
    sort_order  INTEGER DEFAULT 0,
    UNIQUE(source, category, name)
);
"""

INDEXES_SQL = """
-- Core entity lookups
CREATE INDEX IF NOT EXISTS idx_spell_level     ON spell(level);
CREATE INDEX IF NOT EXISTS idx_spell_school    ON spell(school_code);
CREATE INDEX IF NOT EXISTS idx_spell_name      ON spell(name);
CREATE INDEX IF NOT EXISTS idx_monster_cr      ON monster(cr);
CREATE INDEX IF NOT EXISTS idx_monster_type    ON monster(type_name);
CREATE INDEX IF NOT EXISTS idx_monster_name    ON monster(name);
CREATE INDEX IF NOT EXISTS idx_item_rarity     ON item(rarity);
CREATE INDEX IF NOT EXISTS idx_item_type       ON item(type_code);
CREATE INDEX IF NOT EXISTS idx_feat_category   ON feat(category);
CREATE INDEX IF NOT EXISTS idx_deity_pantheon  ON deity(pantheon);
CREATE INDEX IF NOT EXISTS idx_race_size       ON race(size);
CREATE INDEX IF NOT EXISTS idx_dm_ref_section  ON dm_ref_section(source, category, sort_order);

-- Junction table lookups
CREATE INDEX IF NOT EXISTS idx_spell_class_spell ON spell_class(spell_name, spell_source);
CREATE INDEX IF NOT EXISTS idx_spell_class_class ON spell_class(class_name);
CREATE INDEX IF NOT EXISTS idx_monster_env_monster ON monster_environment(monster_name, monster_source);
CREATE INDEX IF NOT EXISTS idx_monster_spell_monster ON monster_spell(monster_name, monster_source);
"""

# ---------------------------------------------------------------------------
# Lookup Data
# ---------------------------------------------------------------------------

SCHOOL_MAP = {
    "A": "Abjuration", "C": "Conjuration", "D": "Divination",
    "E": "Enchantment", "I": "Illusion", "N": "Necromancy",
    "T": "Transmutation", "V": "Evocation"
}

ITEM_TYPE_MAP = {
    "A": "Ammunition", "AF": "Ammunition", "AT": "Artisan's Tools",
    "AG": "Adventuring Gear", "SC": "Spellcasting Focus", "SCF": "Spellcasting Focus",
    "INS": "Instrument", "G": "Adventuring Gear", "LA": "Light Armor",
    "MA": "Medium Armor", "HA": "Heavy Armor", "S": "Shield",
    "M": "Melee Weapon", "R": "Ranged Weapon", "RD": "Rod",
    "RG": "Ring", "ST": "Staff", "WD": "Wand",
    "P": "Potion", "SC": "Scroll", "W": "Wondrous Item",
    "T": "Tool", "TAH": "Trade Good", "TG": "Trade Good",
    "VEH": "Vehicle", "SHP": "Ship", "MNT": "Mount",
    "GV": "Holy Symbol", "GA": "Arcane Focus", "FD": "Food and Drink",
    "CL": "Clothing", "OTH": "Other",
    "AB": "Ammunition", "EXP": "Explosive", "SMN": "Summoning",
    "BOO": "Book", "O": "Other", "C": "Container",
    "BL": "Blowgun Needle", "AR": "Arrow", "PR": "Poison",
    "OBJ": "Object", "VEH": "Vehicle", "SHP": "Ship",
    "T": "Trade Good", "TG": "Trade Good",
}

OPTFEAT_TYPE_MAP = {
    "EI": "Eldritch Invocation", "FS:F": "Fighting Style (Fighter)",
    "FS:P": "Fighting Style (Paladin)", "FS:R": "Fighting Style (Ranger)",
    "MV:B": "Maneuver (Battle Master)", "MV:C": "Maneuver (Cavalier)",
    "PB": "Pact Boon", "AS:V": "Arcane Shot (Variant)",
    "AS": "Arcane Shot", "AI": "Artificer Infusion",
    "MM": "Metamagic", "O": "Other",
    "ED": "Elemental Discipline", "RN": "Rune",
    "AF": "Arcane Firearm", "CS": "Channel Divinity",
}


def insert_lookups(conn):
    """Populate small lookup tables."""
    for code, name in SCHOOL_MAP.items():
        conn.execute("INSERT OR IGNORE INTO school(code, name) VALUES (?, ?)", (code, name))
    for code, name in ITEM_TYPE_MAP.items():
        conn.execute("INSERT OR IGNORE INTO item_type(code, name) VALUES (?, ?)", (code, name))
    for code, name in OPTFEAT_TYPE_MAP.items():
        conn.execute("INSERT OR IGNORE INTO optional_feature_type(code, name) VALUES (?, ?)", (code, name))
    conn.commit()


# ---------------------------------------------------------------------------
# Source extraction from books.json + adventures.json
# ---------------------------------------------------------------------------

def insert_sources(conn):
    known = set()
    for fname in ["books.json", "adventures.json"]:
        path = DATA_DIR / fname
        if not path.exists():
            continue
        data = json_load(path)
        key = "book" if fname == "books.json" else "adventure"
        entries = data.get(key, []) if isinstance(data, dict) else data
        for entry in entries:
            abbr = entry.get("source", "")
            if not abbr or abbr in known:
                continue
            known.add(abbr)
            conn.execute(
                """INSERT OR IGNORE INTO source(abbreviation, name, year, is_adventure, data)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    abbr,
                    entry.get("name", entry.get("fullName", abbr)),
                    entry.get("published"),
                    1 if fname == "adventures.json" else 0,
                    json.dumps(entry, ensure_ascii=False),
                )
            )
    conn.commit()
    return known


# ---------------------------------------------------------------------------
# Generic entity loader
# ---------------------------------------------------------------------------

def load_entities(conn, file_path, entity_key, table, field_map, skip_fields=None):
    """Generic loader: read a JSON file, iterate entities, insert into table.
    field_map: dict of {column_name: (json_key, transform_fn_or_None)}
    """
    if not file_path.exists():
        return 0
    data = json_load(file_path)
    entities = data.get(entity_key, [])
    if not entities:
        return 0

    columns = list(field_map.keys())
    placeholders = ", ".join("?" for _ in columns)
    col_list = ", ".join(columns)
    update_cols = ", ".join(f"{c}=excluded.{c}" for c in columns if c not in ("name", "source"))
    upsert_sql = (
        f"INSERT INTO {table}({col_list}) VALUES ({placeholders}) "
        f"ON CONFLICT(name, source) DO UPDATE SET {update_cols}"
    )

    count = 0
    for ent in entities:
        if not isinstance(ent, dict):
            continue
        row = []
        for col, (key, transform) in field_map.items():
            val = ent.get(key) if isinstance(key, str) else key(ent)
            if transform:
                val = transform(val)
            row.append(val)
        try:
            conn.execute(upsert_sql, row)
            count += 1
        except Exception as e:
            print(f"  Error inserting {ent.get('name','?')} from {file_path.name}: {e}")
    conn.commit()
    return count


# ---------------------------------------------------------------------------
# Specific data loaders
# ---------------------------------------------------------------------------

def insert_races(conn):
    """Races + Subraces"""
    path = DATA_DIR / "races.json"
    if not path.exists():
        return 0
    data = json_load(path)
    count = 0

    for race in data.get("race", []):
        if "name" not in race or "source" not in race:
            continue
        size = race.get("size", [None])[0] if race.get("size") else None
        speed = None
        spd = race.get("speed")
        if isinstance(spd, dict):
            speed = spd.get("walk")
        darkvision = race.get("darkvision")
        lineage = race.get("lineage")

        conn.execute(
            """INSERT OR IGNORE INTO race(name, source, size, speed, darkvision, lineage, has_subraces, data)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                race["name"], race["source"], size, speed, darkvision, lineage,
                1 if any(sr.get("raceName") == race["name"] and sr.get("raceSource") == race["source"]
                         for sr in data.get("subrace", [])) else 0,
                json.dumps(race, ensure_ascii=False),
            )
        )
        count += 1

    for sub in data.get("subrace", []):
        if "name" not in sub:
            continue
        conn.execute(
            """INSERT OR IGNORE INTO subrace(name, source, race_name, race_source, data)
               VALUES (?, ?, ?, ?, ?)""",
            (
                sub["name"], sub.get("source", ""),
                sub.get("raceName", ""), sub.get("raceSource", ""),
                json.dumps(sub, ensure_ascii=False),
            )
        )
        count += 1

    conn.commit()
    return count


def insert_spells(conn):
    """Spells from data/spells/*.json"""
    spells_dir = DATA_DIR / "spells"
    total = 0

    # Pre-load class lookup from generated data
    lookup_path = DATA_DIR / "generated" / "gendata-spell-source-lookup.json"
    class_lookup = {}
    if lookup_path.exists():
        lookup_data = json_load(lookup_path)
        for src_key, spell_map in lookup_data.items():
            for sname_lower, info in spell_map.items():
                classes = info.get("class", {})
                if classes:
                    all_cls = set()
                    for cls_src, cls_dict in classes.items():
                        if isinstance(cls_dict, dict):
                            for cname in cls_dict:
                                cname_clean = cname.split("|")[0].strip()
                                if cname_clean:
                                    all_cls.add(cname_clean)
                    if all_cls:
                        class_lookup.setdefault(src_key, {}).setdefault(sname_lower, all_cls)

    for fpath in sorted(spells_dir.glob("spells-*.json")):
        src_key = fpath.stem.replace("spells-", "")
        data = json_load(fpath)
        for sp in data.get("spell", []):
            time = sp.get("time", [{}])[0]
            range_obj = sp.get("range", {})
            components = sp.get("components", {})
            duration = sp.get("duration", [{}])[0]
            dur = duration.get("duration", {})
            damage_types = sp.get("damageInflict", [])
            saving_throws = sp.get("savingThrow", [])

            mat = components.get("m")
            if isinstance(mat, dict):
                mat = json.dumps(mat, ensure_ascii=False)

            conn.execute(
                """INSERT OR IGNORE INTO spell(
                   name, source, level, school_code, ritual, concentration,
                   time_number, time_unit, range_type, range_distance,
                   components_v, components_s, components_m,
                   duration_type, duration, requires_attack, requires_save,
                   damage_type, heal, data)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    sp["name"], sp["source"], sp.get("level", 0),
                    sp.get("school", ""),
                    1 if sp.get("meta", {}).get("ritual") else 0,
                    1 if duration.get("concentration") else 0,
                    time.get("number"), time.get("unit"),
                    range_obj.get("type"),
                    range_obj.get("distance", {}).get("amount") if isinstance(range_obj.get("distance"), dict) else None,
                    1 if components.get("v") else 0,
                    1 if components.get("s") else 0,
                    mat,
                    duration.get("type"),
                    f"{dur.get('amount', '')} {dur.get('type', '')}".strip() if dur else None,
                    1 if sp.get("spellAttack") else 0,
                    saving_throws[0] if saving_throws else None,
                    ", ".join(damage_types) if damage_types else None,
                    1 if sp.get("healAtSlotLevel") else 0,
                    json.dumps(sp, ensure_ascii=False),
                )
            )

            # Spell -> Class associations via generated lookup
            sname_lower = sp["name"].lower()
            cls_names = class_lookup.get(src_key, {}).get(sname_lower, set())
            for cls_name in cls_names:
                conn.execute(
                    "INSERT OR IGNORE INTO spell_class(spell_name, spell_source, class_name) VALUES (?, ?, ?)",
                    (sp["name"], sp["source"], cls_name)
                )
            total += 1
        conn.commit()
    return total


def parse_cr(value):
    """Parse a CR string ("1/2", "5", ...) without eval()."""
    text = str(value if value is not None else "0").strip()
    try:
        if "/" in text:
            numerator, denominator = text.split("/", 1)
            return float(numerator) / float(denominator)
        return float(text)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def ability_score(value):
    """Return a numeric ability score; newer stat blocks may use objects."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, dict):
        candidate = value.get("number", value.get("value"))
        if isinstance(candidate, (int, float)) and not isinstance(candidate, bool):
            return int(candidate)
    return None


def insert_monsters(conn):
    """Monsters from data/bestiary/*.json"""
    best_dir = DATA_DIR / "bestiary"
    total = 0
    skip = {"foundry.json", "index.json", "template.json", "legendarygroups.json", "fluff-index.json"}

    def _spd_val(v):
        if isinstance(v, dict):
            return v.get("number")
        return v

    for fpath in sorted(best_dir.glob("bestiary-*.json")):
        if fpath.name in skip:
            continue
        data = json_load(fpath)
        for mon in data.get("monster", []):
            if "name" not in mon or "source" not in mon:
                continue
            try:
                size = mon.get("size")
                if isinstance(size, list):
                    size = size[0] if size else None
                elif not isinstance(size, (str, type(None))):
                    size = str(size) if size else None

                type_obj = mon.get("type", "")
                if isinstance(type_obj, str):
                    type_name = type_obj
                elif isinstance(type_obj, dict):
                    inner = type_obj.get("type", "")
                    if isinstance(inner, dict):
                        type_name = json.dumps(inner, ensure_ascii=False)
                    else:
                        type_name = inner
                else:
                    type_name = str(type_obj) if type_obj else ""

                align = mon.get("alignment", "")
                if isinstance(align, str):
                    align_code = align if align else None
                elif isinstance(align, list):
                    align_code = "".join(a[0].upper() if isinstance(a, str) and a else "" for a in align[:2]) if align else None
                else:
                    align_code = None

                ac_vals = mon.get("ac", [])
                if isinstance(ac_vals, list):
                    if ac_vals:
                        first = ac_vals[0]
                        if isinstance(first, (int, float)):
                            ac = first
                        elif isinstance(first, dict):
                            ac = first.get("ac", 0)
                        else:
                            ac = 0
                    else:
                        ac = 0
                elif isinstance(ac_vals, (int, float)):
                    ac = ac_vals
                else:
                    ac = 0

                hp = mon.get("hp", {})
                if not isinstance(hp, dict):
                    hp = {"average": int(hp) if hp else None, "formula": None}

                spd = mon.get("speed", {})
                if not isinstance(spd, dict):
                    spd = {}

                cr_val = mon.get("cr", "0")
                cr_str = str(cr_val.get("cr", cr_val) if isinstance(cr_val, dict) else cr_val)
                xp = None
                cr_float = parse_cr(cr_str)
                xp_table = {0:10, 0.125:25, 0.25:50, 0.5:100, 1:200, 2:450, 3:700, 4:1100, 5:1800,
                            6:2300, 7:2900, 8:3900, 9:5000, 10:5900, 11:7200, 12:8400, 13:10000,
                            14:11500, 15:13000, 16:15000, 17:18000, 18:20000, 19:22000, 20:25000,
                            21:33000, 22:41000, 23:50000, 24:62000, 25:75000, 26:90000, 27:105000,
                            28:120000, 29:135000, 30:155000}
                xp = xp_table.get(cr_float)

                passive = mon.get("passive")
                if isinstance(passive, dict):
                    passive = passive.get("passive", None)

                conn.execute(
                    """INSERT OR IGNORE INTO monster(
                       name, source, size, type_name, alignment_code, ac, hp_average, hp_formula,
                       speed_walk, speed_fly, speed_swim, speed_climb, speed_burrow,
                       str, dex, con, int, wis, cha, cr, passive, xp, data)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        mon["name"], mon["source"], size, type_name, align_code, ac,
                        hp.get("average"), hp.get("formula"),
                        _spd_val(spd.get("walk")), _spd_val(spd.get("fly")),
                        _spd_val(spd.get("swim")), _spd_val(spd.get("climb")),
                        _spd_val(spd.get("burrow")),
                        ability_score(mon.get("str")), ability_score(mon.get("dex")),
                        ability_score(mon.get("con")), ability_score(mon.get("int")),
                        ability_score(mon.get("wis")), ability_score(mon.get("cha")),
                        cr_str, passive, xp,
                        json.dumps(mon, ensure_ascii=False),
                    )
                )

                # Environments
                for env in mon.get("environment", []):
                    if isinstance(env, str):
                        conn.execute(
                            "INSERT OR IGNORE INTO monster_environment(monster_name, monster_source, environment) VALUES (?, ?, ?)",
                            (mon["name"], mon["source"], env)
                        )

                # Spellcasting
                sc = mon.get("spellcasting", [])
                if isinstance(sc, list):
                    for sc_entry in sc:
                        spells_dict = sc_entry.get("spells", {})
                        for slot_lvl, slot_data in spells_dict.items():
                            spell_list = slot_data.get("spells", []) if isinstance(slot_data, dict) else slot_data
                            if isinstance(spell_list, list):
                                for s_name in spell_list:
                                    s_clean = s_name.split("|")[0] if isinstance(s_name, str) else str(s_name)
                                    conn.execute(
                                        "INSERT OR IGNORE INTO monster_spell(monster_name, monster_source, spell_name, usage_type) VALUES (?, ?, ?, ?)",
                                        (mon["name"], mon["source"], s_clean, f"spell:{slot_lvl}")
                                    )
                total += 1
            except Exception as e:
                print(f"  Error processing {mon.get('name','?')} in {fpath.name}: {e}")
        conn.commit()
    return total


def insert_items(conn):
    """Magic items + base items"""
    total = 0
    path = DATA_DIR / "items.json"
    if path.exists():
        data = json_load(path)
        for item in data.get("item", []):
            attune = 0
            attune_tags = None
            if item.get("reqAttune"):
                attune = 1
                if isinstance(item["reqAttune"], str) and item["reqAttune"] not in ("TRUE", "YES"):
                    attune_tags = item["reqAttune"]
            rarity = item.get("rarity", "")
            value = item.get("value")
            conn.execute(
                """INSERT OR IGNORE INTO item(name, source, type_code, rarity, requires_attune, attune_tags, weight, value_cp, tier, data)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    item["name"], item["source"], item.get("type"), rarity,
                    attune, attune_tags, item.get("weight"), value,
                    item.get("tier"),
                    json.dumps(item, ensure_ascii=False),
                )
            )
            total += 1
        conn.commit()

    path = DATA_DIR / "items-base.json"
    if path.exists():
        data = json_load(path)
        for item in data.get("baseitem", []):
            value = item.get("value")
            conn.execute(
                """INSERT OR IGNORE INTO baseitem(name, source, type_code, weight, value_cp, data)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    item["name"], item["source"], item.get("type"),
                    item.get("weight"), value,
                    json.dumps(item, ensure_ascii=False),
                )
            )
            total += 1
        conn.commit()
    return total


def insert_feats(conn):
    path = DATA_DIR / "feats.json"
    if not path.exists():
        return 0
    data = json_load(path)
    total = 0
    for feat in data.get("feat", []):
        prereq = feat.get("prerequisite", [])
        conn.execute(
            """INSERT OR IGNORE INTO feat(name, source, category, prerequisite, data)
               VALUES (?, ?, ?, ?, ?)""",
            (
                feat["name"], feat["source"],
                feat.get("category"),
                json.dumps(prereq, ensure_ascii=False) if prereq else None,
                json.dumps(feat, ensure_ascii=False),
            )
        )
        total += 1
    conn.commit()
    return total


def insert_optional_features(conn):
    path = DATA_DIR / "optionalfeatures.json"
    if not path.exists():
        return 0
    data = json_load(path)
    total = 0
    for of in data.get("optionalfeature", []):
        ft = of.get("featureType", [])
        prereq = of.get("prerequisite", [])
        conn.execute(
            """INSERT OR IGNORE INTO optional_feature(name, source, feature_type, prerequisite, data)
               VALUES (?, ?, ?, ?, ?)""",
            (
                of["name"], of["source"],
                ", ".join(ft) if ft else None,
                json.dumps(prereq, ensure_ascii=False) if prereq else None,
                json.dumps(of, ensure_ascii=False),
            )
        )
        total += 1
    conn.commit()
    return total


def insert_classes(conn):
    class_dir = DATA_DIR / "class"
    total = 0
    for fpath in sorted(class_dir.glob("class-*.json")):
        data = json_load(fpath)
        for cls in data.get("class", []):
            hd = cls.get("hd", {})
            ability = cls.get("primaryAbility", [])
            subclass_title = cls.get("subclassTitle")
            conn.execute(
                """INSERT OR IGNORE INTO class_entry(name, source, edition, hd_faces, primary_ability, subclass_title, data)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    cls["name"], cls["source"], cls.get("edition"),
                    hd.get("faces") if isinstance(hd, dict) else None,
                    ", ".join(list(ability[0].keys())) if ability else None,
                    subclass_title,
                    json.dumps(cls, ensure_ascii=False),
                )
            )
            total += 1
        conn.commit()
    return total


def insert_subclasses(conn):
    """Extract subclass data from the top-level 'subclass' key in class files."""
    class_dir = DATA_DIR / "class"
    total = 0
    for fpath in sorted(class_dir.glob("class-*.json")):
        data = json_load(fpath)
        subclasses = data.get("subclass", [])
        for sc in subclasses:
            if "name" not in sc or "source" not in sc:
                continue
            conn.execute(
                """INSERT OR IGNORE INTO subclass(name, source, class_name, class_source, short_name, data)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    sc["name"], sc["source"],
                    sc.get("className", ""), sc.get("classSource", ""),
                    sc.get("shortName"),
                    json.dumps(sc, ensure_ascii=False),
                )
            )
            total += 1
    conn.commit()
    return total


def insert_conditions(conn):
    path = DATA_DIR / "conditionsdiseases.json"
    if not path.exists():
        return 0
    data = json_load(path)
    total = 0
    for cond in data.get("condition", []):
        conn.execute(
            """INSERT OR IGNORE INTO condition_entry(name, source, is_disease, data)
               VALUES (?, ?, ?, ?)""",
            (cond["name"], cond["source"], 0, json.dumps(cond, ensure_ascii=False))
        )
        total += 1
    conn.commit()
    return total


def insert_deities(conn):
    path = DATA_DIR / "deities.json"
    if not path.exists():
        return 0
    data = json_load(path)
    total = 0
    for deity in data.get("deity", []):
        domains = deity.get("domains", [])
        conn.execute(
            """INSERT OR IGNORE INTO deity(name, source, pantheon, alignment, category, domains, province, data)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                deity["name"], deity.get("source", ""),
                deity.get("pantheon"),
                " ".join(deity.get("alignment", [])),
                deity.get("category"),
                ", ".join(domains) if domains else None,
                deity.get("province"),
                json.dumps(deity, ensure_ascii=False),
            )
        )
        total += 1
    conn.commit()
    return total


def insert_actions(conn):
    path = DATA_DIR / "actions.json"
    if not path.exists():
        return 0
    data = json_load(path)
    total = 0
    for act in data.get("action", []):
        time = act.get("time", [{}])[0]
        time_str = f"{time.get('number', '')} {time.get('unit', '')}".strip() if time else None
        conn.execute(
            """INSERT OR IGNORE INTO action_entry(name, source, time, data)
               VALUES (?, ?, ?, ?)""",
            (act["name"], act["source"], time_str, json.dumps(act, ensure_ascii=False))
        )
        total += 1
    conn.commit()
    return total


def insert_entities_generic(conn):
    """Load all remaining simple entity types."""
    configs = [
        ("backgrounds.json", "background", "background",
         {"name": ("name", None), "source": ("source", None), "edition": ("edition", None)}),
        ("languages.json", "language", "language_entry",
         {"name": ("name", None), "source": ("source", None), "type": ("type", None),
          "script": ("script", None), "typical_speakers": ("typicalSpeakers", lambda v: json.dumps(v, ensure_ascii=False) if v else None)}),
        ("charcreationoptions.json", "charoption", "char_option",
         {"name": ("name", None), "source": ("source", None), "option_type": ("optionType", lambda v: ", ".join(v) if v else None)}),
        ("psionics.json", "psionic", "psionic",
         {"name": ("name", None), "source": ("source", None), "type": ("type", None), "order_name": ("order", None)}),
        ("objects.json", "object", "object_entry",
         {"name": ("name", None), "source": ("source", None), "object_type": ("objectType", None),
          "size": ("size", lambda v: v[0] if v else None), "ac": ("ac", None), "hp": ("hp", None),
          "is_npc": ("isNpc", lambda v: 1 if v else 0)}),
        ("vehicles.json", "vehicle", "vehicle",
         {"name": ("name", None), "source": ("source", None), "vehicle_type": ("vehicleType", None),
          "size": ("size", lambda v: v[0] if v else None), "ac": ("ac", None), "hp": ("hp", None),
          "speed": ("speed", lambda v: json.dumps(v, ensure_ascii=False) if v else None),
          "crew": ("capCrew", None), "passengers": ("capPassenger", None)}),
        ("trapshazards.json", "trap", "trap_entry",
         {"name": ("name", None), "source": ("source", None), "trap_type": ("trapHazType", None)}),
        ("rewards.json", "reward", "reward",
         {"name": ("name", None), "source": ("source", None), "type": ("type", None)}),
        ("cultsboons.json", "cult", "cult",
         {"name": ("name", None), "source": ("source", None), "type": ("type", None)}),
        ("variantrules.json", "variantrule", "variant_rule",
         {"name": ("name", None), "source": ("source", None), "rule_type": ("ruleType", None)}),
        ("skills.json", "skill", "skill",
         {"name": ("name", None), "source": ("source", None), "ability": ("ability", None)}),
        ("senses.json", "sense", "sense",
         {"name": ("name", None), "source": ("source", None)}),
        ("decks.json", "deck", "deck",
         {"name": ("name", None), "source": ("source", None)}),
        ("encounters.json", "encounter", "encounter",
         {"name": ("name", None), "source": ("source", None)}),
    ]

    total = 0
    for fname, ekey, table, field_map in configs:
        path = DATA_DIR / fname
        if not path.exists():
            continue
        data = json_load(path)
        entities = data.get(ekey, [])
        if not entities:
            continue

        columns = list(field_map.keys()) + ["data"]
        placeholders = ", ".join("?" for _ in columns)
        col_list = ", ".join(columns)
        update_cols = ", ".join(f"{c}=excluded.{c}" for c in columns if c not in ("name", "source"))

        for ent in entities:
            if not isinstance(ent, dict):
                continue
            row = []
            for col, (key, transform) in field_map.items():
                val = ent.get(key) if isinstance(key, str) else key(ent)
                if transform:
                    val = transform(val)
                row.append(val)
            row.append(json.dumps(ent, ensure_ascii=False))
            try:
                conn.execute(
                    f"INSERT INTO {table}({col_list}) VALUES ({placeholders}) "
                    f"ON CONFLICT(name, source) DO UPDATE SET {update_cols}",
                    row
                )
                total += 1
            except Exception as e:
                print(f"  Error inserting {ent.get('name','?')} from {fname}: {e}")
        conn.commit()
    return total


def insert_tables_and_names(conn):
    total = 0
    path = DATA_DIR / "tables.json"
    if path.exists():
        data = json_load(path)
        for tbl in data.get("table", []):
            conn.execute(
                """INSERT OR IGNORE INTO table_entry(name, source, caption, data)
                   VALUES (?, ?, ?, ?)""",
                (tbl["name"], tbl["source"], tbl.get("caption"),
                 json.dumps(tbl, ensure_ascii=False))
            )
            total += 1
        conn.commit()

    path = DATA_DIR / "names.json"
    if path.exists():
        data = json_load(path)
        for nt in data.get("name", []):
            conn.execute(
                """INSERT OR IGNORE INTO name_table(name, source, data)
                   VALUES (?, ?, ?)""",
                (nt["name"], nt["source"], json.dumps(nt, ensure_ascii=False))
            )
            total += 1
        conn.commit()
    return total


def insert_legendary_groups(conn):
    path = DATA_DIR / "bestiary" / "legendarygroups.json"
    if not path.exists():
        return 0
    data = json_load(path)
    total = 0
    for lg in data.get("legendaryGroup", []):
        conn.execute(
            """INSERT OR IGNORE INTO legendary_group(name, source, data)
               VALUES (?, ?, ?)""",
            (lg["name"], lg["source"], json.dumps(lg, ensure_ascii=False))
        )
        total += 1
    conn.commit()
    return total


def insert_dmscreen_refs(conn):
    """DM screen / quick-reference rule sections from generated/ book refs.

    The generated file has two halves: ``reference`` describes the books and
    their categories, while ``data`` holds the actual entry blocks. We keep the
    full section JSON so the screen page can render tables and nested entries.
    """
    path = DATA_DIR / "generated" / "bookref-dmscreen.json"
    if not path.exists():
        return 0

    data = json_load(path)
    reference = data.get("reference", {})
    blocks_by_book = data.get("data", {})
    if not isinstance(reference, dict) or not isinstance(blocks_by_book, dict):
        return 0

    total = 0
    for book_id, blocks in blocks_by_book.items():
        if not isinstance(blocks, list):
            continue

        meta = reference.get(book_id, {})
        contents = meta.get("contents", []) if isinstance(meta, dict) else []
        if book_id == "bookref-dmscreen":
            source = "DM Screen"
        elif book_id == "bookref-quick":
            source = "Quick Reference"
        else:
            source = meta.get("name") or book_id

        category_names = []
        header_to_category = {}
        for index, content in enumerate(contents):
            if not isinstance(content, dict):
                continue
            category = content.get("name") or f"Section {index + 1}"
            category_names.append(category)
            for header in content.get("headers", []):
                if isinstance(header, str):
                    header_to_category[header] = category

        sort_order = 0
        for block_index, block in enumerate(blocks):
            if not isinstance(block, dict):
                continue
            for section in block.get("entries", []):
                if not isinstance(section, dict):
                    continue
                name = section.get("name")
                if not name:
                    continue
                category = header_to_category.get(name)
                if not category:
                    category = category_names[block_index] if block_index < len(category_names) else "DM Screen"
                conn.execute(
                    """INSERT INTO dm_ref_section(source, category, name, data, sort_order)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(source, category, name) DO UPDATE SET
                           data = excluded.data,
                           sort_order = excluded.sort_order""",
                    (source, category, name, json.dumps(section, ensure_ascii=False), sort_order),
                )
                sort_order += 1
                total += 1
        conn.commit()

    return total


def insert_environments(conn):
    """Extract unique environments from monsters."""
    envs = conn.execute("SELECT DISTINCT environment FROM monster_environment").fetchall()
    for row in envs:
        if row["environment"]:
            conn.execute("INSERT OR IGNORE INTO environment(name) VALUES (?)", (row["environment"],))
    conn.commit()


def insert_monster_type_lookup(conn):
    """Extract unique monster types from monsters already loaded."""
    rows = conn.execute("SELECT DISTINCT type_name FROM monster WHERE type_name IS NOT NULL").fetchall()
    for row in rows:
        conn.execute("INSERT OR IGNORE INTO monster_type(name) VALUES (?)", (row["type_name"],))
    conn.commit()


def insert_alignment_lookup(conn):
    """Extract unique alignment codes from monsters already loaded."""
    rows = conn.execute("SELECT DISTINCT alignment_code FROM monster WHERE alignment_code IS NOT NULL AND alignment_code != ''").fetchall()
    for row in rows:
        code = row["alignment_code"]
        conn.execute("INSERT OR IGNORE INTO alignment(code, name) VALUES (?, ?)", (code, code))
    conn.commit()


# ---------------------------------------------------------------------------
# Full-Text Search Index
# ---------------------------------------------------------------------------

def build_fts_index(conn):
    """Rebuild the FTS5 search index over every searchable table."""
    conn.execute("DROP TABLE IF EXISTS fts_search")
    conn.execute(
        """CREATE VIRTUAL TABLE fts_search USING fts5(
             entity_type, entity_id UNINDEXED, name, source, subtitle, content,
             tokenize='porter unicode61')"""
    )
    # entity_type is the source table name (stable slug used for URLs/lookups).

    school_names = {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM school")}
    item_type_names = {r["code"]: r["name"] for r in conn.execute("SELECT code, name FROM item_type")}

    def _monster(r):
        return " · ".join(p for p in (f"CR {r['cr']}" if r["cr"] else None, r["type_name"], r["size"]) if p)

    def _spell(r):
        school = school_names.get(r["school_code"], r["school_code"] or "")
        return f"{r['level']}-level {school}".strip()

    def _item(r):
        return " · ".join(p for p in (r["rarity"], item_type_names.get(r["type_code"], r["type_code"] or "")) if p)

    def _baseitem(r):
        return item_type_names.get(r["type_code"], r["type_code"] or "")

    def _deity(r):
        return " · ".join(p for p in (r["pantheon"], r["alignment"]) if p)

    def _size_pair(r):
        return " · ".join(p for p in (r.get("type_name") or r.get("vehicle_type") or r.get("object_type"),
                                      r.get("size")) if p)

    def _join(p):
        return " · ".join(p) if p else None

    def _feat(r):
        return _join([f"Feat · {r['category']}" if r["category"] else "Feat"])

    def _subclass(r):
        return _join([r["class_name"]])

    def _subrace(r):
        return _join(["Subrace · " + r["race_name"]])

    FTS_CONFIGS = [
        ("monster", "Monster", ("cr", "type_name", "size"), _monster),
        ("spell", "Spell", ("level", "school_code"), _spell),
        ("item", "Item", ("rarity", "type_code"), _item),
        ("baseitem", "Item", ("type_code",), _baseitem),
        ("feat", "Feat", ("category",), _feat),
        ("race", "Race", ("size",), lambda r: _join(["Race"] + ([r["size"]] if r["size"] else []))),
        ("subrace", "Subrace", ("race_name",), _subrace),
        ("class_entry", "Class", (), lambda r: "Class"),
        ("subclass", "Subclass", ("class_name",), _subclass),
        ("background", "Background", (), lambda r: "Background"),
        ("optional_feature", "Optional Feature", ("feature_type",), lambda r: r["feature_type"] or None),
        ("condition_entry", "Condition", (), lambda r: "Condition / Disease"),
        ("deity", "Deity", ("pantheon", "alignment"), _deity),
        ("language_entry", "Language", ("type",), lambda r: r["type"] or None),
        ("action_entry", "Action", ("time",), lambda r: r["time"] or None),
        ("char_option", "Character Option", ("option_type",), lambda r: r["option_type"] or None),
        ("psionic", "Psionic", ("type",), lambda r: r["type"] or None),
        ("object_entry", "Object", ("object_type", "size"), _size_pair),
        ("vehicle", "Vehicle", ("vehicle_type", "size"), _size_pair),
        ("trap_entry", "Trap/Hazard", ("trap_type",), lambda r: r["trap_type"] or None),
        ("reward", "Reward", ("type",), lambda r: r["type"] or None),
        ("cult", "Cult/Boon", ("type",), lambda r: r["type"] or None),
        ("variant_rule", "Variant Rule", ("rule_type",), lambda r: r["rule_type"] or None),
        ("skill", "Skill", ("ability",), lambda r: (r["ability"] + " Skill") if r["ability"] else None),
        ("sense", "Sense", (), lambda r: "Sense"),
        ("deck", "Deck", (), lambda r: "Deck"),
        ("encounter", "Encounter", (), lambda r: "Encounter"),
        ("name_table", "Name Table", (), lambda r: "Name Generator"),
        ("table_entry", "Random Table", ("caption",), lambda r: r["caption"] or None),
        ("legendary_group", "Legendary Group", (), lambda r: "Legendary Group"),
        ("dm_ref_section", "DM Screen Rule", ("category",), lambda r: r["category"]),
        ("source", "Source", ("is_adventure",), lambda r: "Adventure" if r["is_adventure"] else "Book"),
    ]

    total = 0
    for table, label, extra_cols, subtitle_fn in FTS_CONFIGS:
        if table == "source":
            select_sql = "SELECT id, name, abbreviation AS source, data, is_adventure FROM source"
            row = conn.execute(select_sql).fetchall()
        else:
            cols = ["id", "name", "source", "data"] + list(extra_cols)
            row = conn.execute(f"SELECT {', '.join(cols)} FROM {table}").fetchall()
        for r in row:
            r = dict(r)
            subtitle = subtitle_fn(r) if subtitle_fn else None
            conn.execute(
                "INSERT INTO fts_search(entity_type, entity_id, name, source, subtitle, content) VALUES (?,?,?,?,?,?)",
                (table, r["id"], r["name"], r["source"], subtitle, r["data"] or ""),
            )
            total += 1
        conn.commit()
    conn.commit()
    return total


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def managed_table_names():
    """Names of the reference tables owned by this ETL (derived from SCHEMA_SQL)."""
    return re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", SCHEMA_SQL)


def main():
    if not DATA_DIR.is_dir():
        raise SystemExit(
            f"Reference JSON not found in {DATA_DIR}. Run `make fetch-data` first."
        )
    # Never delete the whole database: user-data tables (users, campaigns, npcs,
    # sessions_tbl, maps, map_tokens) may live alongside the reference tables in
    # the same file. Only drop the reference tables we own, then rebuild them.
    conn = get_db()
    tables = managed_table_names()
    print(f"Cleaning {len(tables)} managed reference tables...")
    for t in tables:
        conn.execute(f'DROP TABLE IF EXISTS "{t}"')
    conn.commit()

    print("Creating schema...")
    conn.executescript(SCHEMA_SQL)
    conn.executescript(INDEXES_SQL)
    insert_lookups(conn)

    print("Loading sources...")
    sources = insert_sources(conn)
    print(f"  -> {len(sources)} sources loaded")

    print("Loading races/subraces...")
    print(f"  -> {insert_races(conn)} races/subraces")

    print("Loading spells...")
    print(f"  -> {insert_spells(conn)} spells")

    print("Loading monsters...")
    print(f"  -> {insert_monsters(conn)} monsters")

    print("Loading items...")
    print(f"  -> {insert_items(conn)} items")

    print("Loading feats...")
    print(f"  -> {insert_feats(conn)} feats")

    print("Loading optional features...")
    print(f"  -> {insert_optional_features(conn)} optional features")

    print("Loading backgrounds...")
    print(f"  -> {insert_entities_generic_for(conn, 'backgrounds.json', 'background', 'background', ['name', 'source', 'edition'])}")

    print("Loading classes...")
    print(f"  -> {insert_classes(conn)} classes")

    print("Loading subclasses...")
    print(f"  -> {insert_subclasses(conn)} subclasses")

    print("Loading conditions/diseases...")
    print(f"  -> {insert_entities_generic_for(conn, 'conditionsdiseases.json', 'condition', 'condition_entry', ['name', 'source'])}")

    print("Loading deities...")
    print(f"  -> {insert_entities_generic_for(conn, 'deities.json', 'deity', 'deity', ['name', 'source', 'pantheon', 'alignment', 'category', 'domains', 'province'])}")

    print("Loading languages...")
    print(f"  -> {insert_entities_generic_for(conn, 'languages.json', 'language', 'language_entry', ['name', 'source', 'type', 'script', 'typical_speakers'])}")

    print("Loading actions...")
    print(f"  -> {insert_entities_generic_for(conn, 'actions.json', 'action', 'action_entry', ['name', 'source', 'time'])}")

    print("Loading character options...")
    print(f"  -> {insert_entities_generic_for(conn, 'charcreationoptions.json', 'charoption', 'char_option', ['name', 'source', 'option_type'])}")

    print("Loading psionics...")
    print(f"  -> {insert_entities_generic_for(conn, 'psionics.json', 'psionic', 'psionic', ['name', 'source', 'type', 'order_name'])}")

    print("Loading objects...")
    print(f"  -> {insert_entities_generic_for(conn, 'objects.json', 'object', 'object_entry', ['name', 'source', 'object_type', 'size', 'ac', 'hp', 'is_npc'])}")

    print("Loading vehicles...")
    print(f"  -> {insert_entities_generic_for(conn, 'vehicles.json', 'vehicle', 'vehicle', ['name', 'source', 'vehicle_type', 'size', 'ac', 'hp', 'speed', 'crew', 'passengers'])}")

    print("Loading traps/hazards...")
    print(f"  -> {insert_entities_generic_for(conn, 'trapshazards.json', 'trap', 'trap_entry', ['name', 'source', 'trap_type'])}")

    print("Loading rewards...")
    print(f"  -> {insert_entities_generic_for(conn, 'rewards.json', 'reward', 'reward', ['name', 'source', 'type'])}")

    print("Loading cults/boons...")
    print(f"  -> {insert_entities_generic_for(conn, 'cultsboons.json', 'cult', 'cult', ['name', 'source', 'type'])}")

    print("Loading variant rules...")
    print(f"  -> {insert_entities_generic_for(conn, 'variantrules.json', 'variantrule', 'variant_rule', ['name', 'source', 'rule_type'])}")

    print("Loading skills...")
    print(f"  -> {insert_entities_generic_for(conn, 'skills.json', 'skill', 'skill', ['name', 'source', 'ability'])}")

    print("Loading senses...")
    print(f"  -> {insert_entities_generic_for(conn, 'senses.json', 'sense', 'sense', ['name', 'source'])}")

    print("Loading decks...")
    print(f"  -> {insert_entities_generic_for(conn, 'decks.json', 'deck', 'deck', ['name', 'source'])}")

    print("Loading encounters...")
    print(f"  -> {insert_entities_generic_for(conn, 'encounters.json', 'encounter', 'encounter', ['name', 'source'])}")

    print("Loading tables & names...")
    print(f"  -> {insert_entities_generic_for(conn, 'tables.json', 'table', 'table_entry', ['name', 'source', 'caption'])} + {insert_entities_generic_for(conn, 'names.json', 'name', 'name_table', ['name', 'source'])}")

    print("Loading legendary groups...")
    print(f"  -> {insert_legendary_groups(conn)} legendary groups")

    print("Loading DM screen references...")
    print(f"  -> {insert_dmscreen_refs(conn)} references")

    print("Populating environment lookup...")
    insert_environments(conn)
    print("Populating monster type lookup...")
    insert_monster_type_lookup(conn)
    print("Populating alignment lookup...")
    insert_alignment_lookup(conn)

    print("Building full-text search index...")
    fts_count = build_fts_index(conn)
    print(f"  -> {fts_count} entries indexed")

    # Stats
    print("\n" + "=" * 55)
    print("DATABASE SUMMARY")
    print("=" * 55)
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables = [r["name"] for r in cur.fetchall()]
    for tbl in tables:
        cnt = conn.execute(f"SELECT COUNT(*) as c FROM \"{tbl}\"").fetchone()["c"]
        print(f"  {tbl:35s} {cnt:>6d} rows")

    db_size = DB_PATH.stat().st_size
    print(f"\n  Database size: {db_size / 1024 / 1024:.2f} MB")
    print(f"  File: {DB_PATH}")
    conn.close()


def insert_entities_generic_for(conn, fname, ekey, table, cols):
    """Simplified generic loader used by the main() function above."""
    path = DATA_DIR / fname
    if not path.exists():
        return 0
    data = json_load(path)
    entities = data.get(ekey, [])
    if not entities:
        return 0

    extra_cols = [c for c in cols if c not in ("name", "source")]
    all_cols = cols + ["data"]
    placeholders = ", ".join("?" for _ in all_cols)
    col_list = ", ".join(all_cols)
    update_cols = ", ".join(f"{c}=excluded.{c}" for c in all_cols if c not in ("name", "source"))

    total = 0
    for ent in entities:
        if not isinstance(ent, dict):
            continue
        row = []
        for c in cols:
            if c == "time":
                t = ent.get("time", [{}])
                if isinstance(t, list):
                    t = t[0] if t else {}
                if isinstance(t, dict):
                    row.append(f"{t.get('number', '')} {t.get('unit', '')}".strip() if t else None)
                elif isinstance(t, str):
                    row.append(t)
                else:
                    row.append(None)
            elif c == "ac":
                ac_val = ent.get(c)
                if isinstance(ac_val, dict):
                    row.append(ac_val.get("ac"))
                elif isinstance(ac_val, list):
                    if ac_val:
                        first = ac_val[0]
                        if isinstance(first, dict):
                            row.append(first.get("ac", first.get("ac", 0)))
                        elif isinstance(first, (int, float)):
                            row.append(first)
                        else:
                            row.append(0)
                    else:
                        row.append(0)
                elif isinstance(ac_val, (int, float)):
                    row.append(ac_val)
                else:
                    row.append(None)
            elif c == "hp":
                hp_val = ent.get(c)
                if isinstance(hp_val, dict):
                    row.append(hp_val.get("average") or hp_val.get("hp") or None)
                elif isinstance(hp_val, (int, float)):
                    row.append(hp_val)
                else:
                    row.append(None)
            elif c == "typical_speakers":
                v = ent.get("typicalSpeakers")
                row.append(json.dumps(v, ensure_ascii=False) if v else None)
            elif c == "option_type":
                v = ent.get("optionType")
                row.append(", ".join(v) if v else None)
            elif c == "is_npc":
                row.append(1 if ent.get("isNpc") else 0)
            elif c == "size":
                v = ent.get(c)
                row.append(v[0] if isinstance(v, list) else v)
            elif c == "speed":
                v = ent.get(c)
                row.append(json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v)
            elif c == "alignment" and table == "deity":
                v = ent.get("alignment", [])
                row.append(" ".join(v) if v else None)
            elif c == "domains":
                v = ent.get("domains", [])
                row.append(", ".join(v) if v else None)
            elif c == "province":
                row.append(ent.get("province"))
            elif c == "order_name":
                row.append(ent.get("order"))
            elif c == "object_type":
                row.append(ent.get("objectType"))
            elif c == "vehicle_type":
                row.append(ent.get("vehicleType"))
            elif c == "trap_type":
                row.append(ent.get("trapHazType"))
            elif c == "rule_type":
                row.append(ent.get("ruleType"))
            elif c == "ability" and table == "skill":
                row.append(ent.get("ability"))
            elif c == "edition":
                row.append(ent.get("edition"))
            else:
                row.append(ent.get(c))
        row.append(json.dumps(ent, ensure_ascii=False))
        try:
            conn.execute(
                f"INSERT INTO {table}({col_list}) VALUES ({placeholders}) "
                f"ON CONFLICT(name, source) DO UPDATE SET {update_cols}",
                row
            )
            total += 1
        except Exception as e:
            print(f"  Error inserting {ent.get('name','?')} from {fname}: {e}")
    conn.commit()
    return total


if __name__ == "__main__":
    main()
