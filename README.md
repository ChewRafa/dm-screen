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

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

Open http://localhost:8000 in your browser.

## Tech Stack

- **Backend:** Python / FastAPI
- **Templates:** Jinja2
- **Database:** SQLite
- **Frontend:** Vanilla JavaScript + CSS

## License

MIT
