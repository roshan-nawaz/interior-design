"""Wall finder on small hand-made shapes with known answers (metres)."""

import math

import pytest

from interior_design.recognition.walls import find_walls


def rect(x0, y0, x1, y1, layer="WALL"):
    """The four sides of a rectangle as (segment, layer) pairs."""
    return [
        ((x0, y0, x1, y0), layer),
        ((x1, y0, x1, y1), layer),
        ((x1, y1, x0, y1), layer),
        ((x0, y1, x0, y0), layer),
    ]


def test_room_gives_four_walls():
    # outer 4.2 x 3.2 m, inner face 0.2 m in: four 0.2 m walls, corners not joined
    walls, unmatched = find_walls(rect(0, 0, 4.2, 3.2) + rect(0.2, 0.2, 4.0, 3.0))
    assert len(walls) == 4
    assert all(w.thickness_m == pytest.approx(0.2) for w in walls)
    assert sorted(w.length_m for w in walls) == pytest.approx([2.8, 2.8, 3.8, 3.8])
    # the outer faces run 0.2 m past the inner ones at each end: 8 corner stubs
    assert unmatched == pytest.approx(1.6)
    assert [w.id for w in walls] == ["W1", "W2", "W3", "W4"]


def test_centre_line_is_midway_between_faces():
    walls, _ = find_walls([((0, 0, 5, 0), "WALL"), ((0, 0.2, 5, 0.2), "WALL")])
    (w,) = walls
    assert w.start == pytest.approx((0, 0.1))
    assert w.end == pytest.approx((5, 0.1))
    assert w.layer == "WALL"


def test_door_gap_splits_a_wall():
    faces = [
        ((0, 0, 2, 0), "WALL"), ((0, 0.2, 2, 0.2), "WALL"),
        ((2.9, 0, 5, 0), "WALL"), ((2.9, 0.2, 5, 0.2), "WALL"),
    ]
    walls, unmatched = find_walls(faces)
    assert sorted(w.length_m for w in walls) == pytest.approx([2.0, 2.1])
    assert unmatched == pytest.approx(0)


def test_touching_pieces_join_into_one_wall():
    # one face drawn as a single line, the other as two lines meeting at x = 2
    faces = [
        ((0, 0, 5, 0), "WALL"),
        ((0, 0.2, 2, 0.2), "WALL"), ((2, 0.2, 5, 0.2), "WALL"),
    ]
    walls, _ = find_walls(faces)
    (w,) = walls
    assert w.length_m == pytest.approx(5.0)


def test_single_line_is_not_a_wall():
    walls, unmatched = find_walls([((0, 0, 3, 0), "WALL")])
    assert walls == []
    assert unmatched == pytest.approx(3.0)


def test_lines_too_far_apart_are_not_a_wall():
    walls, _ = find_walls([((0, 0, 3, 0), "WALL"), ((0, 0.6, 3, 0.6), "WALL")])
    assert walls == []


def test_thin_partition_wins_over_wider_pairing():
    # three lines at y = 0, 0.1, 0.3: the middle line pairs with the nearer one
    faces = [((0, 0, 4, 0), "WALL"), ((0, 0.1, 4, 0.1), "WALL"), ((0, 0.3, 4, 0.3), "WALL")]
    walls, unmatched = find_walls(faces)
    (w,) = walls
    assert w.thickness_m == pytest.approx(0.1)
    assert unmatched == pytest.approx(4.0)


def test_slanted_wall():
    # a 0.2 m wall at 30 degrees, far from the origin like a real drawing
    a = math.radians(30)
    ux, uy, nx, ny = math.cos(a), math.sin(a), -math.sin(a), math.cos(a)
    ox, oy = 300.0, 150.0
    f1 = (ox, oy, ox + 4 * ux, oy + 4 * uy)
    f2 = (ox + 0.2 * nx, oy + 0.2 * ny, ox + 4 * ux + 0.2 * nx, oy + 4 * uy + 0.2 * ny)
    walls, _ = find_walls([(f1, "WALL"), (f2, "WALL")])
    (w,) = walls
    assert w.thickness_m == pytest.approx(0.2, abs=1e-3)
    assert w.length_m == pytest.approx(4.0, abs=1e-3)


def test_wall_end_caps_are_not_walls():
    # the two short caps closing a 0.2 m wall are 5 m apart: no pairing; and two
    # 0.2 m caps of a stub 0.15 m long must not become a wall across the stub
    faces = [
        ((0, 0, 0.15, 0), "WALL"), ((0, 0.2, 0.15, 0.2), "WALL"),  # stub faces, 0.15 long
        ((0, 0, 0, 0.2), "WALL"), ((0.15, 0, 0.15, 0.2), "WALL"),  # its caps, 0.15 apart
    ]
    walls, _ = find_walls(faces)
    # the caps (0.2 long, 0.15 apart) read as a 0.15 m wall 0.2 long; the stub faces
    # (0.15 long, 0.2 apart) are shorter than they are thick and are dropped
    assert len(walls) == 1
    assert walls[0].thickness_m == pytest.approx(0.15)
