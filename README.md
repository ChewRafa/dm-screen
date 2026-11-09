# DMScreen

A web-based Dungeon Master screen for tabletop RPGs. Manage campaigns, NPCs, combat encounters, and session notes from your browser.

## Features

- **Campaign Management** — Create, edit, clone, and delete campaigns with world details, plot threads, and tags
- **NPC Library** — Store NPC stats, descriptions, and backstories, optionally linked to campaigns
- **Combat Tracker** — Quick-access NPC stats per campaign with built-in dice rolling (d4–d100)
- **Session Notes** — Log session summaries tied to campaigns
- **Search** — Full-text search across campaigns and NPCs
- **Authentication** — User registration and login with bcrypt password hashing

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
same database are preserved.

The fetched data belongs to Wizards of the Coast and is provided by
[5e.tools](https://5e.tools). It is subject to 5e.tools' terms and applicable
copyright law; keep it out of version control. See [NOTICE](NOTICE).

## Tech Stack

- **Backend:** Python / FastAPI
- **Templates:** Jinja2
- **Database:** SQLite
- **Frontend:** Vanilla JavaScript + CSS

## License

Copyright (C) 2026 DMScreen.

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, version 3 of the License.

This program is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
PARTICULAR PURPOSE. See the [GNU General Public License](LICENSE) for details.
