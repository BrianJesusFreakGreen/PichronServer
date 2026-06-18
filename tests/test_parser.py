import unittest

from gpsreader.parser import parse_line


class ParserTests(unittest.TestCase):
    def test_current_gps_line_with_mcu_timestamp(self):
        parsed = parse_line("GPS, 39.5113411, -77.1260223, 0.000, 0, 3538577", sequence=7)

        self.assertEqual(parsed.kind, "gps")
        self.assertIsNotNone(parsed.point)
        self.assertEqual(parsed.point.sequence, 7)
        self.assertEqual(parsed.point.mcu_time_us, 3538577)
        self.assertAlmostEqual(parsed.point.lat, 39.5113411)
        self.assertAlmostEqual(parsed.point.lon, -77.1260223)

    def test_legacy_gps_line_without_timestamp(self):
        parsed = parse_line("GPS, 39.5113068, -77.1251984, 0.539, 127", sequence=3)

        self.assertEqual(parsed.kind, "gps")
        self.assertIsNone(parsed.point.mcu_time_us)
        self.assertEqual(parsed.point.effective_time_us, 300000)

    def test_boot_event(self):
        parsed = parse_line("BOOT")

        self.assertEqual(parsed.kind, "event")
        self.assertEqual(parsed.event_type, "boot")


if __name__ == "__main__":
    unittest.main()
