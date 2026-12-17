"""单元测试：Maidenhead 网格换算（非法输入返回 None，绝不猜测）。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentradio.geo import maidenhead_to_latlon  # noqa: E402


class TestGeo(unittest.TestCase):
    def test_4char_grid_center(self):
        # JO55 覆盖 55-56°N、10-12°E（丹麦/南挪威），中心 55.5N 11E
        lat, lon = maidenhead_to_latlon("JO55")
        self.assertAlmostEqual(lat, 55.5, places=3)
        self.assertAlmostEqual(lon, 11.0, places=3)

    def test_6char_grid(self):
        # IO91ea ≈ 51.0N 1.6W（伦敦西部）
        lat, lon = maidenhead_to_latlon("IO91ea")
        self.assertTrue(50.9 < lat < 51.2)
        self.assertTrue(-1.7 < lon < -1.5)

    def test_invalid_returns_none(self):
        for bad in ("", "XX55", "JO", "JO55VSX", "9999", None, "JO5A"):
            self.assertIsNone(maidenhead_to_latlon(bad), f"应拒绝 {bad!r}")

    def test_lowercase_ok(self):
        self.assertIsNotNone(maidenhead_to_latlon("jo55vs"))


if __name__ == "__main__":
    unittest.main()
