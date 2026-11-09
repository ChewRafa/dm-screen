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
make run
```

Or manually:

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

Open http://localhost:8000 in your browser.

Run `make help` to see all available targets (tests, reference-data ETL, database backup, cleanup).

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
