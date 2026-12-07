import unittest

from app.media_timeline import TimelineAlignment


class TimelineAlignmentTests(unittest.TestCase):
    def test_stream_offsets_map_to_one_media_timeline(self):
        alignment = TimelineAlignment(
            audio_offset_seconds=0.5,
            video_offset_seconds=1.25,
            transcript_offset_seconds=0.5,
            editor_origin_seconds=2.0,
        )
        audio_media = alignment.to_media_time(4.0, "audio")
        video_media = alignment.to_media_time(3.25, "video")
        transcript_media = alignment.to_media_time(4.0, "transcript")
        self.assertEqual(audio_media, 4.5)
        self.assertEqual(video_media, 4.5)
        self.assertEqual(transcript_media, audio_media)
        self.assertEqual(alignment.media_to_editor_time(video_media), 2.5)
        self.assertEqual(alignment.editor_to_media_time(2.5), video_media)

    def test_negative_stream_offset_is_valid_and_round_trips(self):
        alignment = TimelineAlignment(audio_offset_seconds=-0.125)
        media_time = alignment.to_media_time(0.2, "audio")
        self.assertAlmostEqual(media_time, 0.075)
        self.assertAlmostEqual(alignment.from_media_time(media_time, "audio"), 0.2)

    def test_unknown_offset_never_defaults_to_zero(self):
        with self.assertRaisesRegex(ValueError, "offset.*unknown"):
            TimelineAlignment().to_media_time(1.0, "video")

    def test_non_finite_offsets_and_timestamps_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            TimelineAlignment(video_offset_seconds=float("nan"))
        with self.assertRaisesRegex(ValueError, "finite"):
            TimelineAlignment(audio_offset_seconds=0).to_media_time(float("inf"), "audio")

    def test_serialized_provenance_declares_time_domain_and_unknowns(self):
        evidence = TimelineAlignment(video_offset_seconds=1.25).as_evidence()
        self.assertEqual(evidence["canonical_domain"], "source_media_presentation_seconds")
        self.assertEqual(evidence["video_offset_seconds"], 1.25)
        self.assertIsNone(evidence["audio_offset_seconds"])


if __name__ == "__main__":
    unittest.main()

