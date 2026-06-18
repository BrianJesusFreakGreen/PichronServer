import unittest

from gpsreader.laps import assign_laps, build_lap_stats, filter_implausible_points
from gpsreader.models import GPSPoint


class LapTests(unittest.TestCase):
    def test_assigns_laps_by_crossing_start_finish_line(self):
        points = [
            GPSPoint(0.0, 0.0, 20.0, 1000, mcu_time_us=0, sequence=0),
            GPSPoint(0.0001, 0.0, 20.0, 1000, mcu_time_us=1_000_000, sequence=1),
            GPSPoint(0.0002, 0.0, 20.0, 1000, mcu_time_us=2_000_000, sequence=2),
        ]
        start_finish = ((0.00005, -0.0001), (0.00005, 0.0001))

        crossing_timestamps = assign_laps(points, start_finish)
        stats = build_lap_stats(points, crossing_timestamps)

        self.assertEqual(crossing_timestamps, [1_000_000])
        self.assertEqual([point.lap for point in points], [0, 1, 1])
        self.assertEqual(len(stats), 2)
        self.assertEqual(stats[0]["label"], "Out lap")
        self.assertEqual(stats[1]["label"], "Lap 1")

    def test_rejects_implausible_gps_jump(self):
        points = [
            GPSPoint(39.0, -77.0, 20.0, 1000, mcu_time_us=0, sequence=0),
            GPSPoint(40.0, -78.0, 20.0, 1000, mcu_time_us=100_000, sequence=1),
        ]

        accepted, rejected = filter_implausible_points(points)

        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(rejected), 1)


if __name__ == "__main__":
    unittest.main()
