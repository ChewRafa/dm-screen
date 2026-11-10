# DMScreen

A web-based Dungeon Master screen for tabletop RPGs. Manage campaigns, NPCs, combat encounters, and session notes from your browser.

## Features

- **DM's Screen** — A configurable table-side board at `/screen` with drag-and-drop widgets, 1/2/3-column widths, and per-user saved layouts
- **Campaign Management** — Create, edit, clone, and delete campaigns with world details, plot threads, and tags
- **NPC Library** — Store NPC stats, descriptions, and backstories, optionally linked to campaigns
- **Combat Tracker** — Quick-access NPC stats per campaign with built-in dice rolling (d4–d100)
- **Rules Reference** — Browse and search imported 5e.tools monsters, spells, items, conditions, and DM screen rules
- **Random Tables** — Roll on imported tables and name generators directly from the screen
- **Session Notes** — Log session summaries tied to campaigns
- **Search** — Full-text search across campaigns, NPCs, and reference content
- **Authentication** — User registration and login with bcrypt password hashing

### DM's Screen Widgets

Add, reorder (drag while editing), resize, and remove these widgets from `/screen`:

- Quick Reference rules sections
- Pinned monsters, spells, items, and other references
- Filterable condition rules
- Initiative tracker with per-campaign NPC import
- Dice roller
- Random tables and name generators
- Campaign summary
- Autosaving session notes

Layouts are stored per user in SQLite. Initiative and dice history stay in the
browser's local storage, so each widget keeps its own ephemeral state.

## Quick Start

With `make` (creates a `.venv` automatically):

```bash
make install
make fetch-data
make run
```

Or manually:

```bash
pip install -r requirements.txt
python scripts/fetch_5etools.py
python scripts/etl_5etools.py
uvicorn main:app --reload
```

Open http://localhost:8000 in your browser.

Run `make help` to see all available targets (tests, reference-data updates, database backup, cleanup).

## Reference Data

The 5e.tools reference database is **not distributed with this repository**.
Fetch it locally into gitignored paths:

```bash
make fetch-data   # download JSON into data/5etools/data/
make etl          # build the reference tables in data/5etools.db
```

To update an existing install:

```bash
make update       # back up the DB, fetch only changed files, rebuild the reference tables
make data-status  # show cached version, last fetch, and database size
```

Downloads use conditional HTTP requests (ETag/Last-Modified), so repeat runs
only fetch files that changed. The ETL rebuild takes a few seconds and only
replaces its own reference tables — campaigns, NPCs, maps, and sessions in the
same database are preserved. The ETL also imports the DM Screen and Quick
Reference rule sections used by the `/screen` widgets.

The fetched data belongs to Wizards of the Coast and is provided by
[5e.tools](https://5e.tools). It is subject to 5e.tools' terms and applicable
copyright law; keep it out of version control. See [NOTICE](NOTICE).

## Tech Stack

- **Backend:** Python / FastAPI
- **Templates:** Jinja2
- **Database:** SQLite
- **Frontend:** Vanilla JavaScript, Alpine.js, HTMX, and CSS

## License

Copyright (C) 2026 DMScreen.

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, version 3 of the License.

This program is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
PARTICULAR PURPOSE. See the [GNU General Public License](LICENSE) for details.
