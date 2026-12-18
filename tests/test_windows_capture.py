"""Portable checks of the Windows capture command and fork protocol."""
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "windows"))
from display import Monitor, capture_command


class WindowsCaptureTests(unittest.TestCase):
    def setUp(self):
        self.monitor = Monitor("DISPLAY2", -1920, 0, 1920, 1080, False)
        self.args = SimpleNamespace(fps=60, gop=60, bitrate="20M")

    def test_nvenc_uses_matched_adapter_without_readback(self):
        command = capture_command("ffmpeg", self.monitor, self.args, "h264_nvenc", (1, 2))
        self.assertIn("d3d11va=desktop:1", command)
        graph = command[command.index("-filter_complex") + 1]
        self.assertIn("output_idx=2", graph)
        self.assertNotIn("hwdownload", graph)
        self.assertEqual(command[command.index("-bf") + 1], "0")
        self.assertEqual(command[-3:], ["-f", "h264", "pipe:1"])

    def test_cpu_downloads_gpu_frames(self):
        command = capture_command("ffmpeg", self.monitor, self.args, "libx264", (1, 2))
        self.assertIn("hwdownload", command[command.index("-filter_complex") + 1])
        self.assertIn("zerolatency", command)

    def test_gdi_captures_only_selected_extended_region(self):
        command = capture_command("ffmpeg", self.monitor, self.args, "libx264")
        self.assertEqual(command[command.index("-offset_x") + 1], "-1920")
        self.assertEqual(command[command.index("-video_size") + 1], "1920x1080")


if __name__ == "__main__":
    unittest.main()
