import unittest

from app.audio_window_metrics import parse_energy_windows


class AudioWindowMetricsTests(unittest.TestCase):
    def test_parses_window_levels_and_relative_changes(self):
        metadata = """frame:0 pts:0 pts_time:0
lavfi.astats.Overall.RMS_level=-30
lavfi.astats.Overall.Peak_level=-20
frame:1 pts:4000 pts_time:0.5
lavfi.astats.Overall.RMS_level=-18
lavfi.astats.Overall.Peak_level=-8
frame:2 pts:8000 pts_time:1.0
lavfi.astats.Overall.RMS_level=-20
lavfi.astats.Overall.Peak_level=-10
"""
        windows = parse_energy_windows(metadata, 1.5, 0.5)
        self.assertEqual([(w["start_seconds"], w["end_seconds"]) for w in windows], [(0.0, 0.5), (0.5, 1.0), (1.0, 1.5)])
        self.assertIsNone(windows[0]["relative_change_db"])
        self.assertEqual(windows[1]["change_direction"], "increase")
        self.assertEqual(windows[2]["change_direction"], "steady")

    def test_silence_has_a_documented_finite_floor(self):
        metadata = "frame:0 pts:0 pts_time:0\nlavfi.astats.Overall.RMS_level=-inf\nlavfi.astats.Overall.Peak_level=-inf\n"
        window = parse_energy_windows(metadata, 1.0, 1.0)[0]
        self.assertEqual(window["rms_dbfs"], -120.0)
        self.assertEqual(window["peak_dbfs"], -120.0)

    def test_invalid_or_repeated_frame_timestamps_are_not_reused(self):
        metadata = """frame:0 pts:0 pts_time:N/A
lavfi.astats.Overall.RMS_level=-20
lavfi.astats.Overall.Peak_level=-10
frame:1 pts:0 pts_time:0.5
lavfi.astats.Overall.RMS_level=-20
lavfi.astats.Overall.Peak_level=-10
frame:2 pts:4000 pts_time:0.5
lavfi.astats.Overall.RMS_level=-18
lavfi.astats.Overall.Peak_level=-8
"""
        windows = parse_energy_windows(metadata, 1.0, 0.5)
        self.assertEqual(len(windows), 1)
        self.assertEqual(windows[0]["start_seconds"], 0.5)

    def test_rejects_invalid_parameters(self):
        with self.assertRaises(ValueError):
            parse_energy_windows("", 0, 1)
        with self.assertRaises(ValueError):
            parse_energy_windows("", 1, 0.1)


if __name__ == "__main__":
    unittest.main()

