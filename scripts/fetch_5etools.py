#!/usr/bin/env python3
"""Download the 5e.tools reference JSON used by scripts/etl_5etools.py.

The cache lives in ``data/5etools/data/`` and is gitignored; no 5e.tools
content is stored in the repository. Re-running this script revalidates every
file with its ETag/Last-Modified header and only downloads files that changed.

Usage:
    python scripts/fetch_5etools.py
    python scripts/fetch_5etools.py --status
    python scripts/fetch_5etools.py --base-url https://mirror.example/data
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_BASE_URL = "https://5e.tools/data"
DEFAULT_DEST = BASE_DIR / "data" / "5etools" / "data"
DEFAULT_STATE = BASE_DIR / "data" / "5etools" / ".fetch-state.json"
DEFAULT_CHANGED_FLAG = BASE_DIR / "data" / "5etools" / ".fetch-changed"

# 5e.tools uses Cloudflare bot filtering. A bare "Mozilla/5.0" User-Agent is
# challenged; a normal browser fingerprint is served the JSON normally. We do
# not attempt to solve challenges -- if 5e.tools blocks the request we report it
# and the caller can retry later or point --base-url at a mirror.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# Root-level JSON files consumed by the ETL (see scripts/etl_5etools.py).
ROOT_FILES = (
    "actions.json",
    "adventures.json",
    "backgrounds.json",
    "books.json",
    "charcreationoptions.json",
    "conditionsdiseases.json",
    "cultsboons.json",
    "decks.json",
    "deities.json",
    "encounters.json",
    "feats.json",
    "items-base.json",
    "items.json",
    "languages.json",
    "names.json",
    "objects.json",
    "optionalfeatures.json",
    "psionics.json",
    "races.json",
    "rewards.json",
    "senses.json",
    "skills.json",
    "tables.json",
    "trapshazards.json",
    "variantrules.json",
    "vehicles.json",
)

# Index files map source keys to the actual per-book files.
INDEX_FILES = (
    ("spells/index.json", "spells"),
    ("class/index.json", "class"),
    ("bestiary/index.json", "bestiary"),
)

EXTRA_FILES = (
    "bestiary/legendarygroups.json",
    "generated/gendata-spell-source-lookup.json",
    "generated/bookref-dmscreen.json",
    "changelog.json",  # version metadata only; not used by the ETL
)

MANAGED_PREFIXES = ("spells/", "class/", "bestiary/", "generated/")


class FetchError(RuntimeError):
    """A permanent (non-retryable) fetch failure."""


def build_manifest(indexes: dict[str, dict[str, str]]) -> list[str]:
    """Combine the fixed file list with the per-book files from the indexes."""
    paths = list(ROOT_FILES)
    for index_path, directory in INDEX_FILES:
        paths.append(index_path)
        for filename in indexes.get(index_path, {}).values():
            paths.append(f"{directory}/{filename}")
    paths.extend(EXTRA_FILES)
    # Preserve order while removing duplicates.
    return list(dict.fromkeys(paths))


def load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"files": {}}
    if not isinstance(data, dict):
        return {"files": {}}
    if not isinstance(data.get("files"), dict):
        data["files"] = {}
    return data


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def save_state(path: Path, state: dict) -> None:
    payload = json.dumps(state, indent=2, sort_keys=True) + "\n"
    atomic_write(path, payload.encode("utf-8"))


def request_headers(
    old_meta: dict | None, *, force: bool, base_url: str
) -> dict[str, str]:
    referer = base_url.split("/data", 1)[0] or "https://5e.tools"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json,text/plain,*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": referer + "/",
    }
    if not force and old_meta:
        if old_meta.get("etag"):
            headers["If-None-Match"] = old_meta["etag"]
        elif old_meta.get("last_modified"):
            headers["If-Modified-Since"] = old_meta["last_modified"]
    return headers


def fetch_remote(
    base_url: str,
    rel_path: str,
    old_meta: dict | None,
    *,
    force: bool,
    timeout: float,
    retries: int,
) -> tuple[bytes | None, dict | None]:
    """Return (body, metadata) or (None, None) for HTTP 304."""
    url = f"{base_url.rstrip('/')}/{rel_path}"
    last_error = "request failed"

    for attempt in range(1, retries + 1):
        request = urllib.request.Request(
            url,
            headers=request_headers(old_meta, force=force, base_url=base_url),
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
                content_type = response.headers.get("Content-Type", "")
                etag = response.headers.get("ETag")
                last_modified = response.headers.get("Last-Modified")
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return None, None
            if exc.code == 403:
                raise FetchError(
                    f"{rel_path}: HTTP 403 from 5e.tools (Cloudflare challenge "
                    "or blocked request). Retry later, or pass --base-url with "
                    "an accessible mirror."
                ) from exc
            last_error = f"HTTP {exc.code}"
            if exc.code == 429 or 500 <= exc.code < 600:
                if attempt < retries:
                    time.sleep(1.5 * attempt)
                    continue
            raise FetchError(f"{rel_path}: {last_error}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = str(exc)
            if attempt < retries:
                time.sleep(1.5 * attempt)
                continue
            raise FetchError(f"{rel_path}: {last_error}") from exc

        if "json" not in content_type and "text/plain" not in content_type:
            raise FetchError(
                f"{rel_path}: unexpected Content-Type {content_type!r} "
                "(not JSON; refusing to cache the response)"
            )
        try:
            json.loads(body)
        except json.JSONDecodeError as exc:
            raise FetchError(f"{rel_path}: invalid JSON ({exc})") from exc

        meta = {
            "etag": etag,
            "last_modified": last_modified,
            "sha256": hashlib.sha256(body).hexdigest(),
            "size": len(body),
        }
        return body, meta

    raise FetchError(f"{rel_path}: {last_error}")


def sync_file(
    base_url: str,
    rel_path: str,
    dest: Path,
    old_meta: dict | None,
    *,
    force: bool,
    dry_run: bool,
    timeout: float,
    retries: int,
) -> tuple[str, dict, bool, bytes | None]:
    """Fetch one file, write it when changed, and return its new state."""
    target = dest / rel_path
    if not target.is_file():
        # We cannot revalidate a file we do not have.
        old_meta = None
        force = True

    body, meta = fetch_remote(
        base_url,
        rel_path,
        old_meta,
        force=force,
        timeout=timeout,
        retries=retries,
    )
    if body is None:  # HTTP 304
        return rel_path, old_meta or {}, False, None

    changed = (
        not old_meta
        or old_meta.get("sha256") != meta["sha256"]
        or not target.is_file()
    )
    if changed and not dry_run:
        atomic_write(target, body)
    return rel_path, meta, changed, body


def read_index(target: Path, body: bytes | None) -> dict[str, str]:
    try:
        data = json.loads(body if body is not None else target.read_bytes())
    except (OSError, json.JSONDecodeError) as exc:
        raise FetchError(f"Cannot read index {target.name}: {exc}") from exc
    if not isinstance(data, dict) or not all(
        isinstance(value, str) for value in data.values()
    ):
        raise FetchError(f"Unexpected index format in {target.name}")
    return data


def read_version(dest: Path) -> tuple[str | None, str | None]:
    target = dest / "changelog.json"
    try:
        entries = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, None
    if isinstance(entries, list) and entries and isinstance(entries[-1], dict):
        return entries[-1].get("ver"), entries[-1].get("date")
    return None, None


def prune_stale(dest: Path, previous_files: dict, manifest: list[str]) -> list[str]:
    """Delete files that were tracked before but are no longer in the manifest."""
    dest_root = dest.resolve()
    keep = set(manifest)
    removed: list[str] = []
    for rel_path in sorted(set(previous_files) - keep):
        target = (dest / rel_path).resolve()
        try:
            target.relative_to(dest_root)
        except ValueError:
            continue
        if target.is_file():
            target.unlink()
            removed.append(rel_path)
    # Drop now-empty directories inside the cache (leave dest itself).
    for directory in sorted(
        (p for p in dest.rglob("*") if p.is_dir()),
        key=lambda p: len(p.parts),
        reverse=True,
    ):
        try:
            directory.rmdir()
        except OSError:
            pass
    return removed


def print_status(args: argparse.Namespace) -> int:
    dest = Path(args.dest)
    state = load_state(Path(args.state))
    files = state.get("files", {})
    cache_files = [p for p in dest.rglob("*") if p.is_file()] if dest.is_dir() else []
    cache_size = sum(p.stat().st_size for p in cache_files)
    db_path = BASE_DIR / "data" / "5etools.db"

    print("5e.tools reference data")
    print(f"  source:      {state.get('base_url', args.base_url)}")
    print(f"  version:     {state.get('version') or 'unknown'}"
          + (f" ({state['version_date']})" if state.get("version_date") else ""))
    print(f"  last fetch:  {state.get('fetched_at') or 'never'}")
    print(f"  cache:       {len(cache_files)} files, {cache_size / 1024 / 1024:.1f} MiB")
    if files:
        print(f"  tracked:     {len(files)} files")
    if db_path.is_file():
        print(f"  database:    {db_path} ({db_path.stat().st_size / 1024 / 1024:.1f} MiB)")
    else:
        print(f"  database:    {db_path} (missing; run `make etl`)")
    return 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download the 5e.tools reference JSON used by the ETL."
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL,
                        help=f"data base URL (default: {DEFAULT_BASE_URL})")
    parser.add_argument("--dest", default=str(DEFAULT_DEST),
                        help="cache directory (default: data/5etools/data)")
    parser.add_argument("--state", default=str(DEFAULT_STATE),
                        help="ETag/hash state file")
    parser.add_argument("--changed-flag", default=str(DEFAULT_CHANGED_FLAG),
                        help="file written with 1/0 to signal changes")
    parser.add_argument("--jobs", type=int, default=6,
                        help="parallel downloads (1-16, default: 6)")
    parser.add_argument("--timeout", type=float, default=60,
                        help="per-request timeout in seconds (default: 60)")
    parser.add_argument("--retries", type=int, default=3,
                        help="attempts per file on transient errors (default: 3)")
    parser.add_argument("--force", action="store_true",
                        help="ignore conditional headers and re-download everything")
    parser.add_argument("--dry-run", action="store_true",
                        help="report what would change without writing files")
    parser.add_argument("--no-prune", action="store_true",
                        help="keep cached files that are no longer in the manifest")
    parser.add_argument("--status", action="store_true",
                        help="show cache/database status and exit")
    args = parser.parse_args(argv)
    if not 1 <= args.jobs <= 16:
        parser.error("--jobs must be between 1 and 16")
    if args.retries < 1:
        parser.error("--retries must be at least 1")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.status:
        return print_status(args)

    dest = Path(args.dest)
    state_path = Path(args.state)
    state = load_state(state_path)
    previous_files = dict(state.get("files", {}))
    new_files: dict[str, dict] = {}
    errors: list[str] = []
    downloaded = unchanged = 0
    changed_any = False

    dest.mkdir(parents=True, exist_ok=True)

    # Index files must be current before the manifest can be built.
    indexes: dict[str, dict[str, str]] = {}
    for index_path, _directory in INDEX_FILES:
        try:
            _rel, meta, changed, body = sync_file(
                args.base_url,
                index_path,
                dest,
                previous_files.get(index_path),
                force=args.force,
                dry_run=args.dry_run,
                timeout=args.timeout,
                retries=args.retries,
            )
        except FetchError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        new_files[index_path] = meta
        changed_any = changed_any or changed
        if changed:
            downloaded += 1
        else:
            unchanged += 1
        indexes[index_path] = read_index(dest / index_path, body)

    manifest = build_manifest(indexes)
    pending = [p for p in manifest if p not in new_files]

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {
            pool.submit(
                sync_file,
                args.base_url,
                rel_path,
                dest,
                previous_files.get(rel_path),
                force=args.force,
                dry_run=args.dry_run,
                timeout=args.timeout,
                retries=args.retries,
            ): rel_path
            for rel_path in pending
        }
        for future in as_completed(futures):
            rel_path = futures[future]
            try:
                _rel, meta, changed, _body = future.result()
            except FetchError as exc:
                errors.append(str(exc))
                continue
            new_files[rel_path] = meta
            changed_any = changed_any or changed
            if changed:
                downloaded += 1
            else:
                unchanged += 1

    removed = []
    if not errors and not args.no_prune:
        removed = prune_stale(dest, previous_files, manifest)
        changed_any = changed_any or bool(removed)

    version, version_date = read_version(dest)
    state = {
        "base_url": args.base_url,
        "version": version,
        "version_date": version_date,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": new_files,
    }
    if not args.dry_run:
        save_state(state_path, state)
        atomic_write(
            Path(args.changed_flag), b"1" if changed_any else b"0"
        )

    label = f"{version} ({version_date})" if version else "unknown version"
    print(f"5e.tools reference data: {label}")
    print(f"  source:     {args.base_url}")
    print(f"  downloaded: {downloaded}  unchanged: {unchanged}  "
          f"removed: {len(removed)}  failed: {len(errors)}")
    if args.dry_run:
        print("  dry run:    no files written")
    print(f"  status:     {'changed' if changed_any else 'up to date'}")

    if errors:
        for message in errors[:10]:
            print(f"  error: {message}", file=sys.stderr)
        if len(errors) > 10:
            print(f"  ... and {len(errors) - 10} more errors", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
