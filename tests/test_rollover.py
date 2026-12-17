"""单元测试：聚合分桶必须用 received_at（接收时刻 UTC），
spot 文本内的 HHMMZ 无日期，跨日回卷（2359Z→0000Z）不得分错桶。"""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentradio.db import minute_bucket  # noqa: E402


def utc_ts(y, mo, d, h, mi, s):
    return datetime(y, mo, d, h, mi, s, tzinfo=timezone.utc).timestamp()


class TestRollover(unittest.TestCase):
    def test_2359_to_0000_lands_in_different_buckets(self):
        """23:59:59Z 与 00:00:01Z 分属两天不同分钟桶。"""
        t1 = utc_ts(2026, 12, 16, 23, 59, 59)
        t2 = utc_ts(2026, 12, 17, 0, 0, 1)
        self.assertNotEqual(minute_bucket(t1), minute_bucket(t2))
        self.assertEqual(minute_bucket(t2) - minute_bucket(t1), 60)

    def test_bucket_ignores_spot_hhmmz(self):
        """分桶只看 received_at：即使 spot 文本写着 2359Z，
        它落在哪个桶由接收时刻决定（本系统从不解析 HHMMZ 用于聚合）。"""
        received = utc_ts(2026, 12, 17, 0, 0, 30)
        self.assertEqual(minute_bucket(received), int(utc_ts(2026, 12, 17, 0, 0, 0)))

    def test_same_minute_same_bucket(self):
        t1 = utc_ts(2026, 12, 16, 8, 0, 0)
        t2 = utc_ts(2026, 12, 16, 8, 0, 59)
        self.assertEqual(minute_bucket(t1), minute_bucket(t2))


if __name__ == "__main__":
    unittest.main()
