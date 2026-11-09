"""Tests for the 5e.tools fetch manifest.

These keep ``scripts/fetch_5etools.py`` in sync with the files consumed by
``scripts/etl_5etools.py``. They do not hit the network.
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FETCH_PATH = ROOT / "scripts" / "fetch_5etools.py"
ETL_PATH = ROOT / "scripts" / "etl_5etools.py"

# Names referenced by the ETL that are either optional, sub-paths, or skipped.
NON_ROOT_NAMES = {
    "bookref-dmscreen.json",
    "gendata-spell-source-lookup.json",
    "legendarygroups.json",
    "fluff-index.json",
    "foundry.json",
    "index.json",
    "template.json",
}


def load_fetch_module():
    spec = importlib.util.spec_from_file_location("fetch_5etools", FETCH_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def etl_root_files() -> set[str]:
    source = ETL_PATH.read_text(encoding="utf-8")
    names = set(re.findall(r"[\"']([A-Za-z0-9_-]+\.json)[\"']", source))
    return names - NON_ROOT_NAMES


def test_root_files_cover_etl() -> None:
    fetch = load_fetch_module()
    missing = etl_root_files() - set(fetch.ROOT_FILES)
    assert not missing, f"ETL reads files missing from the fetch manifest: {sorted(missing)}"


def test_required_root_files_present() -> None:
    fetch = load_fetch_module()
    for name in ("backgrounds.json", "races.json", "books.json", "adventures.json"):
        assert name in fetch.ROOT_FILES


def test_build_manifest_expands_indexes() -> None:
    fetch = load_fetch_module()
    indexes = {
        "spells/index.json": {"PHB": "spells-phb.json"},
        "class/index.json": {"wizard": "class-wizard.json"},
        "bestiary/index.json": {"MM": "bestiary-mm.json"},
    }
    manifest = fetch.build_manifest(indexes)
    assert "spells/spells-phb.json" in manifest
    assert "class/class-wizard.json" in manifest
    assert "bestiary/bestiary-mm.json" in manifest
    assert "spells/index.json" in manifest
    for name in ("backgrounds.json", "bestiary/legendarygroups.json",
                 "generated/bookref-dmscreen.json", "changelog.json"):
        assert name in manifest


def test_manifest_matches_local_cache_when_present() -> None:
    fetch = load_fetch_module()
    cache = ROOT / "data" / "5etools" / "data"
    if not cache.is_dir():
        pytest.skip("5e.tools cache not fetched")

    indexes = {}
    for index_path, _directory in fetch.INDEX_FILES:
        indexes[index_path] = json.loads((cache / index_path).read_text(encoding="utf-8"))

    missing = [p for p in fetch.build_manifest(indexes) if not (cache / p).is_file()]
    assert not missing, f"cache is incomplete; run `make fetch-data`: {missing[:5]}"
