# Private Steam Playtime Tracker

A small local Python script that saves daily snapshots of your Steam library's cumulative playtime and calculates estimated monthly playtime from the differences.

It uses only Python's standard library. Your API key and playtime database stay on your computer.

## 1. Requirements

- Python 3.10 or newer
- Your Steam Web API key
- Your 17-digit SteamID64

## 2. Configure credentials

Set these environment variables. Do not paste your API key into the script or commit it to source control.

### Windows PowerShell

```powershell
[Environment]::SetEnvironmentVariable("STEAM_API_KEY", "YOUR_API_KEY", "User")
[Environment]::SetEnvironmentVariable("STEAM_ID", "YOUR_17_DIGIT_STEAM_ID", "User")
```

Close and reopen PowerShell after setting them.

### macOS / Linux (bash or zsh)

Add these lines to `~/.zshrc`, `~/.bashrc`, or another shell startup file:

```bash
export STEAM_API_KEY="YOUR_API_KEY"
export STEAM_ID="YOUR_17_DIGIT_STEAM_ID"
```

Then reload the file, for example: `source ~/.zshrc`.

## 3. Take your first snapshot

In the folder containing `steam_tracker.py`:

```bash
python steam_tracker.py snapshot
```

This first run establishes the baseline. It cannot calculate a playtime delta until a later snapshot exists.

Run it again the next day:

```bash
python steam_tracker.py snapshot
```

## 4. View a monthly report

Current UTC month:

```bash
python steam_tracker.py report
```

Specific month:

```bash
python steam_tracker.py report 2026-12
```

## 5. Schedule daily snapshots

Schedule this command once per day:

```bash
python /full/path/to/steam_tracker.py snapshot
```

- Windows: use Task Scheduler, trigger **Daily**, and set the action to run `python` with the script path and `snapshot` argument.
- macOS/Linux: use cron, for example `5 0 * * * /usr/bin/python3 /full/path/to/steam_tracker.py snapshot`.

Make sure the scheduled task runs with the same environment variables configured above. On Windows, a scheduled task may not inherit variables until the user signs out and back in.

## Data and calculation notes

- The SQLite file `steam_playtime.sqlite3` is created beside the script by default.
- Set `STEAM_DB` to choose a different database location.
- Each snapshot stores the cumulative minutes reported by Steam for each game.
- Monthly deltas are attributed to the date of the later snapshot. Daily snapshots therefore give a useful estimate, but they are not exact session-level records.
- A game first appearing after the initial snapshot is not counted until a subsequent snapshot establishes a baseline.
- Negative counter changes are ignored, as they may indicate a Steam correction or reset.
- Keep the database backed up; it contains your historical records.
