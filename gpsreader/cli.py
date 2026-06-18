from __future__ import annotations

import argparse
from pathlib import Path

from .db import Database
from .ingest import import_log_file


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gpsreader")
    parser.add_argument(
        "--db",
        default=None,
        help="SQLite database path. Defaults to data/gpsreader.sqlite.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init-db", help="Create or update the database schema.")
    subparsers.add_parser("seed-default-track", help="Create the original hard-coded timing line.")

    import_parser = subparsers.add_parser("import-log", help="Import a raw GPS log file.")
    import_parser.add_argument("path")
    import_parser.add_argument("--name", default=None)
    import_parser.add_argument("--started-at", default=None)
    import_parser.add_argument("--track-id", type=int, default=None)
    import_parser.add_argument(
        "--seed-default-track",
        action="store_true",
        help="Use the original hard-coded start/finish line if no track id is provided.",
    )

    recalc_parser = subparsers.add_parser("recalc", help="Recalculate laps for one session.")
    recalc_parser.add_argument("session_id", type=int)

    serve_parser = subparsers.add_parser("serve", help="Run the local web service.")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8000)
    serve_parser.add_argument("--reload", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    db = Database(args.db)
    db.initialize()

    if args.command == "init-db":
        print(f"Initialized {db.path}")
        return 0

    if args.command == "seed-default-track":
        track_id = db.seed_default_track()
        print(f"Default track id: {track_id}")
        return 0

    if args.command == "import-log":
        track_id = args.track_id
        if track_id is None and args.seed_default_track:
            track_id = db.seed_default_track()

        result = import_log_file(
            db,
            Path(args.path),
            name=args.name,
            started_at=args.started_at,
            track_id=track_id,
        )
        print(
            "Imported session {session_id}: {points} point(s), {events} event(s), {laps} lap row(s)".format(
                **result
            )
        )
        return 0

    if args.command == "recalc":
        laps = db.recalculate_laps(args.session_id)
        print(f"Recalculated {len(laps)} lap row(s)")
        return 0

    if args.command == "serve":
        import uvicorn

        uvicorn.run(
            "gpsreader.api:app",
            host=args.host,
            port=args.port,
            reload=args.reload,
        )
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
