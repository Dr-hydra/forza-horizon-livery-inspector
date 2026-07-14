from __future__ import annotations

import struct
import unittest

from fh_livery_inspector.gyvl import GyvlTreeParser
from fh_livery_inspector.livery_preview import world_point


class SkewConventionTests(unittest.TestCase):
    def test_layergroup_exports_saved_skew_in_game_memory_direction(self) -> None:
        payload = bytearray(b"gyvl" + b"\x00" * 8)
        payload.extend(b"\x03")
        payload.extend(struct.pack("<4f", 0.0, 0.0, 1.0, 0.0))
        payload.extend(b"\x00")
        payload.extend(struct.pack("<HI", 1, 0))
        payload.extend(b"\x00")
        payload.extend(b"\x02")
        payload.extend(struct.pack("<H6f", 0x0065, 0.0, 0.0, 0.0, 1.0, 1.0, 0.5))
        payload.extend(bytes((0, 0, 255, 255, 0)))
        payload.extend(b"\x01")

        result = GyvlTreeParser(bytes(payload)).parse_painter_json()

        self.assertEqual(result["shape_count"], 1)
        self.assertEqual(len(result["shapes"]), 1)
        self.assertAlmostEqual(result["shapes"][0]["data"][5], 0.5)

    def test_preview_converts_memory_skew_to_visual_direction(self) -> None:
        data = [0.0, 0.0, 1.0, 1.0, 0.0, 0.5]

        x, y = world_point(data, 0.0, 1.0)

        self.assertAlmostEqual(x, -0.5)
        self.assertAlmostEqual(y, 1.0)


if __name__ == "__main__":
    unittest.main()
