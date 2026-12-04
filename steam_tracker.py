#!/usr/bin/env python3
"""
Private Steam playtime tracker.

Commands:
  python steam_tracker.py snapshot
  python steam_tracker.py report
  python steam_tracker.py report 2026-12

Configuration (environment variables):
  STEAM_API_KEY  Your Steam Web API key
  STEAM_ID       Your 17-digit SteamID64
  STEAM_DB       Optional SQLite database path (default: steam_playtime.sqlite3)

Uses only the Python standard library.
"""

import argparse
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

API_URL = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"


def database_path() -> Path:
    return Path(os.environ.get("STEAM_DB", "steam_playtime.sqlite3")).expanduser()


def connect_db() -> sqlite3.Connection:
    conn = sqlite3.connect(database_path())
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            captured_at TEXT NOT NULL UNIQUE
        );

        CREATE TABLE IF NOT EXISTS snapshot_games (
            snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
            appid INTEGER NOT NULL,
            name TEXT NOT NULL,
            playtime_minutes INTEGER NOT NULL,
            PRIMARY KEY (snapshot_id, appid)
        );

        CREATE INDEX IF NOT EXISTS idx_snapshots_captured_at
            ON snapshots(captured_at);
        CREATE INDEX IF NOT EXISTS idx_snapshot_games_appid
            ON snapshot_games(appid);
        """
    )
    return conn


def fetch_library() -> list[dict]:
    api_key = os.environ.get("STEAM_API_KEY")
    steam_id = os.environ.get("STEAM_ID")

    if not api_key or not steam_id:
        raise RuntimeError(
            "Set STEAM_API_KEY and STEAM_ID environment variables first."
        )

    params = urllib.parse.urlencode(
        {
            "key": api_key,
            "steamid": steam_id,
            "include_appinfo": "true",
            "include_played_free_games": "true",
        }
    )
    request = urllib.request.Request(
        f"{API_URL}?{params}",
        headers={"User-Agent": "PersonalSteamPlaytimeTracker/1.0"},
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Steam API returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach Steam: {exc.reason}") from exc

    result = payload.get("response", {})
    if "games" not in result:
        raise RuntimeError(
            "Steam returned no 'games' field. No snapshot was saved. "
            "Check your API key, SteamID64, and game-details visibility."
        )

    games = result["games"]
    if not isinstance(games, list):
        raise RuntimeError("Steam returned an unexpected games response.")

    cleaned = []
    for game in games:
        if "appid" not in game or "playtime_forever" not in game:
            continue
        cleaned.append(
            {
                "appid": int(game["appid"]),
                "name": game.get("name") or f"App {game['appid']}",
                "playtime_minutes": int(game["playtime_forever"]),
            }
        )
    return cleaned


def take_snapshot() -> None:
    games = fetch_library()
    captured_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with connect_db() as conn:
        previous = conn.execute(
            "SELECT id, captured_at FROM snapshots ORDER BY captured_at DESC LIMIT 1"
        ).fetchone()

        cursor = conn.execute(
            "INSERT INTO snapshots (captured_at) VALUES (?)", (captured_at,)
        )
        snapshot_id = cursor.lastrowid
        conn.executemany(
            """
            INSERT INTO snapshot_games
                (snapshot_id, appid, name, playtime_minutes)
            VALUES (?, ?, ?, ?)
            """,
            [
                (snapshot_id, g["appid"], g["name"], g["playtime_minutes"])
                for g in games
            ],
        )

    print(f"Saved snapshot: {captured_at}")
    print(f"Games recorded: {len(games)}")
    print(f"Database: {database_path().resolve()}")

    if previous:
        print(f"Previous snapshot: {previous[1]}")
        print("Use 'report' to see estimated playtime between snapshots.")
    else:
        print("This is your baseline snapshot. Take another snapshot later to calculate playtime.")


def month_bounds(month_text: str) -> tuple[str, str]:
    try:
        month = datetime.strptime(month_text, "%Y-%m").date()
    except ValueError as exc:
        raise ValueError("Month must be in YYYY-MM format, e.g. 2026-12.") from exc

    start = month.replace(day=1)
    if month.month == 12:
        end = date(month.year + 1, 1, 1)
    else:
        end = date(month.year, month.month + 1, 1)
    return start.isoformat(), end.isoformat()


def report(month_text: str | None) -> None:
    with connect_db() as conn:
        snapshots = conn.execute(
            "SELECT id, captured_at FROM snapshots ORDER BY captured_at"
        ).fetchall()

        if len(snapshots) < 2:
            print("You need at least two snapshots before playtime deltas can be calculated.")
            return

        # Load each snapshot's game counters. Deltas are attributed to the date
        # of the later snapshot; this makes daily snapshots useful for monthly
        # estimates without pretending the API provides session-level timestamps.
        by_snapshot: dict[int, dict[int, tuple[str, int]]] = {}
        for snapshot_id, _ in snapshots:
            rows = conn.execute(
                """
                SELECT appid, name, playtime_minutes
                FROM snapshot_games WHERE snapshot_id = ?
                """,
                (snapshot_id,),
            ).fetchall()
            by_snapshot[snapshot_id] = {
                appid: (name, minutes) for appid, name, minutes in rows
            }

    totals: dict[int, dict] = {}
    overall = 0
    skipped_resets = 0
    selected_month = month_text or datetime.now(timezone.utc).strftime("%Y-%m")
    start_date, end_date = month_bounds(selected_month)

    for index in range(1, len(snapshots)):
        previous_id, _ = snapshots[index - 1]
        current_id, current_time = snapshots[index]
        current_day = current_time[:10]
        if not (start_date <= current_day < end_date):
            continue

        previous_games = by_snapshot[previous_id]
        current_games = by_snapshot[current_id]

        for appid, (name, current_minutes) in current_games.items():
            if appid not in previous_games:
                # Newly observed game: no reliable baseline, so don't count its
                # lifetime playtime as newly played time.
                continue
            previous_minutes = previous_games[appid][1]
            delta = current_minutes - previous_minutes
            if delta < 0:
                # Counters can occasionally be reset or corrected by Steam.
                skipped_resets += 1
                continue
            if delta == 0:
                continue

            item = totals.setdefault(appid, {"name": name, "minutes": 0})
            item["name"] = name
            item["minutes"] += delta
            overall += delta

    print(f"\nEstimated Steam playtime: {selected_month}")
    print("-" * 56)
    if not totals:
        print("No measurable playtime deltas found for this month.")
        print("Make sure you have snapshots on consecutive days covering this period.")
    else:
        print(f"{'Game':38} {'Hours':>10}")
        print("-" * 56)
        for item in sorted(totals.values(), key=lambda x: x["minutes"], reverse=True):
            hours = item["minutes"] / 60
            print(f"{item['name'][:38]:38} {hours:10.2f}")
        print("-" * 56)
        print(f"{'TOTAL':38} {overall / 60:10.2f}")

    if skipped_resets:
        print(f"\nNote: ignored {skipped_resets} negative counter change(s).")
    print(
        "\nNote: deltas are assigned to the date of the later snapshot. "
        "Daily snapshots make monthly estimates close, but not session-exact."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Track your private Steam playtime.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("snapshot", help="Fetch your library and save a snapshot.")
    report_parser = subparsers.add_parser("report", help="Show estimated playtime for a month.")
    report_parser.add_argument(
        "month", nargs="?", help="Month in YYYY-MM format (default: current UTC month)."
    )
    args = parser.parse_args()

    try:
        if args.command == "snapshot":
            take_snapshot()
        elif args.command == "report":
            report(args.month)
        return 0
    except (RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
