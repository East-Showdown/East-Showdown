"""Bake Dnipro dam directions from the crossing CSV. Run with Python + NumPy.
The Kyiv mesh's local road axis is (4, -2) in map X/Z. Keep entity yaw at
zero, so the render path cannot reinterpret the angles on creation or reload.
"""
from pathlib import Path
import math
import struct

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
DAMS = ROOT / "gfx/models/buildings/dams"
CROSSINGS = {
    "KANIVSKAYA_HPP_STRAIT": "kaniv",
    "KREMENCHUG_HPP_STRAIT": "kremenchuk",
    "SREDNEDNEPR_HPP_STRAIT": "kamianske",
    "DNIPRO_HPP_STRAIT": "dnipro",
    "KAKHOVKA_STRAIT": "kakhovka",
}


def floats(data):
    """Writable views of PDX float properties. Preserve the other bytes verbatim."""
    assert data[:4] == b"@@b@"
    offset, node = 4, ""
    while offset < len(data):
        if data[offset] == 91:
            end = data.index(0, offset)
            node = data[offset:end].decode()
            offset = end + 1
            continue
        assert data[offset] == 33
        size = data[offset + 1]
        offset += 2
        key = data[offset:offset + size].decode()
        offset += size
        kind, count = struct.unpack_from("<cI", data, offset)
        offset += 5
        if kind == b"s":
            for _ in range(count):
                offset += 4 + struct.unpack_from("<I", data, offset)[0]
        else:
            assert kind in (b"f", b"i")
            if kind == b"f":
                yield node, key, np.frombuffer(data, "<f4", count, offset)
            offset += count * 4
    assert offset == len(data)


def bake(suffix, name, angle):
    data = bytearray((DAMS / ("es_kyiv_hpp" + suffix)).read_bytes())
    c, s = math.cos(angle), math.sin(angle)
    rotation = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    for node, key, values in floats(data):
        if key in ("p", "n", "ta", "t", "q"):
            # Conjugating each joint rotation by the new basis rotates the
            # vector part of its quaternion and leaves the scalar unchanged.
            vectors = values.reshape(-1, 4 if key in ("ta", "q") else 3)[:, :3]
            vectors[:] = vectors @ rotation.T
            if node == "[[[mesh" and key == "p":
                low, high = vectors.min(0), vectors.max(0)
            if node.startswith("[[outlet") and key == "q":
                values[:] = [0, math.sin(angle / 2), 0, math.cos(angle / 2)]
        elif key == "tx":
            if len(values) == 12:  # translation-only inverse bind matrices
                assert np.allclose(values[:9].reshape(3, 3), np.eye(3))
                values[9:] = rotation @ values[9:]
            else:  # particle locators
                matrix = values.reshape(4, 4)
                matrix[3, :3] = rotation @ matrix[3, :3]
                if node.startswith("[[outlet"):
                    matrix[:3, :3] = rotation.T
        elif key == "boundingsphere":
            values[:3] = (high + low) / 2
            values[3] = np.linalg.norm(high - low) / 2
        elif node == "[[[[aabb":
            values[:] = low if key == "min" else high
    (DAMS / (f"es_{name}_hpp" + suffix)).write_bytes(data)


def main():
    found = set()
    for line in (ROOT / "map/adjacencies.csv").read_text(encoding="utf-8-sig").splitlines():
        row = line.split(";")
        if len(row) < 9 or row[8] not in CROSSINGS:
            continue
        name = CROSSINGS[row[8]]
        x, z, end_x, end_z = map(int, row[4:8])
        dx, dz = end_x - x, end_z - z
        if name == "kakhovka":  # discharge southwest towards Kherson
            dx, dz = -dx, -dz
        angle = math.atan2(-dz, dx) - math.atan2(2, 4)
        for suffix in (".mesh", "_idle.anim", "_breach.anim", "_ruin.anim"):
            bake(suffix, name, angle)
        found.add(name)
    assert found == set(CROSSINGS.values())


if __name__ == "__main__":
    main()
