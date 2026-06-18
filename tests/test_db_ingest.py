import tempfile
import unittest
from pathlib import Path

from gpsreader.db import Database
from gpsreader.ingest import import_log_file


class DatabaseIngestTests(unittest.TestCase):
    def test_import_log_creates_session_points_and_laps(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            db = Database(temp_path / "gpsreader.sqlite")
            db.initialize()
            track_id = db.create_track(
                "Test Track",
                lat1=0.00005,
                lon1=-0.0001,
                lat2=0.00005,
                lon2=0.0001,
            )
            log_path = temp_path / "mini-log.txt"
            log_path.write_text(
                "\n".join(
                    [
                        "BOOT",
                        "GPS, 0.0, 0.0, 20.0, 1000, 0",
                        "GPS, 0.0001, 0.0, 20.0, 1000, 1000000",
                        "GPS, 0.0002, 0.0, 20.0, 1000, 2000000",
                    ]
                ),
                encoding="utf-8",
            )

            result = import_log_file(db, log_path, track_id=track_id)
            session = db.get_session(result["session_id"])
            points = db.read_session_points(result["session_id"], valid_only=True)
            laps = db.get_laps(result["session_id"])

            self.assertEqual(result["points"], 3)
            self.assertEqual(session["track_id"], track_id)
            self.assertEqual(len(points), 3)
            self.assertEqual(len(laps), 2)
            self.assertEqual(laps[0]["label"], "Out lap")
            self.assertEqual(laps[1]["label"], "Lap 1")

    def test_timing_line_can_move_without_recalculating_existing_laps(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            db = Database(temp_path / "gpsreader.sqlite")
            db.initialize()
            track_id = db.create_track(
                "Test Track",
                lat1=0.00005,
                lon1=-0.0001,
                lat2=0.00005,
                lon2=0.0001,
            )
            log_path = temp_path / "mini-log.txt"
            log_path.write_text(
                "\n".join(
                    [
                        "GPS, 0.0, 0.0, 20.0, 1000, 0",
                        "GPS, 0.0001, 0.0, 20.0, 1000, 1000000",
                        "GPS, 0.0002, 0.0, 20.0, 1000, 2000000",
                    ]
                ),
                encoding="utf-8",
            )

            result = import_log_file(db, log_path, track_id=track_id)
            original_laps = db.get_laps(result["session_id"])
            self.assertEqual(len(original_laps), 2)

            db.update_timing_line(
                track_id=track_id,
                lat1=1.0,
                lon1=1.0,
                lat2=1.0001,
                lon2=1.0001,
            )

            preserved_laps = db.get_laps(result["session_id"])
            self.assertEqual(len(preserved_laps), 2)
            self.assertEqual(
                [lap["lap_number"] for lap in preserved_laps],
                [lap["lap_number"] for lap in original_laps],
            )

            recalculated = db.recalculate_track_sessions(track_id)
            reparsed_laps = db.get_laps(result["session_id"])
            self.assertEqual(recalculated, 1)
            self.assertEqual(len(reparsed_laps), 1)
            self.assertEqual(reparsed_laps[0]["lap_number"], 0)


if __name__ == "__main__":
    unittest.main()
