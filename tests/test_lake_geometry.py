import json
import sys
from pathlib import Path

from shapely.geometry import Polygon
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from session_worlds import (
    BROWSER_WORLD_VERSION,
    GREAT_LAKE_NAMES,
    LAKE_SIMPLIFY_TOLERANCE_PX,
    CanvasProjection,
    _great_lake_obstacles,
    _load_great_lake_rings,
    _move_point_outside_obstacles,
    write_world_json,
)


def test_pinned_data_contains_all_five_great_lakes():
    assert {name for name, _ring in _load_great_lake_rings()} == GREAT_LAKE_NAMES


def test_obstacles_are_merged_simplified_and_bounded():
    projection = CanvasProjection(640, [])
    obstacles = _great_lake_obstacles(
        projection,
        canvas_size=640,
    )

    assert {obstacle["name"] for obstacle in obstacles} == {"Great Lakes"}
    for obstacle in obstacles:
        points = obstacle["points"]
        bounds = obstacle["bounds"]
        assert 3 <= len(points) < 250
        assert bounds["minX"] == min(point[0] for point in points)
        assert bounds["minY"] == min(point[1] for point in points)
        assert bounds["maxX"] == max(point[0] for point in points)
        assert bounds["maxY"] == max(point[1] for point in points)

    polygons = [Polygon(obstacle["points"]) for obstacle in obstacles]
    for index, polygon in enumerate(polygons):
        for other in polygons[index + 1 :]:
            assert polygon.intersection(other).area == 0

    merged_lakes = unary_union(polygons)
    source_lakes = unary_union(
        [
            Polygon(
                [
                    (
                        projection.project(lat, lng)["x"],
                        projection.project(lat, lng)["y"],
                    )
                    for lat, lng in source_ring
                ]
            )
            for _name, source_ring in _load_great_lake_rings()
        ]
    )
    assert merged_lakes.hausdorff_distance(source_lakes) <= (
        LAKE_SIMPLIFY_TOLERANCE_PX + 0.25
    )


def test_lakes_outside_the_projected_world_are_discarded():
    california_projection = CanvasProjection(
        640,
        [(34.0, -119.0), (35.0, -117.0)],
    )
    assert (
        _great_lake_obstacles(
            california_projection,
            canvas_size=640,
        )
        == []
    )


def test_spawn_inside_an_obstacle_is_moved_beyond_its_bounds():
    obstacle = {
        "points": [[10, 10], [20, 10], [20, 20], [10, 20]],
        "bounds": {"minX": 10, "minY": 10, "maxX": 20, "maxY": 20},
    }
    moved = _move_point_outside_obstacles(15, 15, [obstacle])
    assert moved["x"] < 10 or moved["x"] > 20 or moved["y"] < 10 or moved["y"] > 20


def test_cached_browser_world_contains_lake_obstacles(tmp_path):
    path = tmp_path / "world.json"
    write_world_json(
        path=path,
        browser_world_version=BROWSER_WORLD_VERSION,
        session_label="01_2026-06-22T00_00_00Z",
        canvas_size=640,
        trial_seconds=300,
        coin_radius=10,
        coin_bonus=0.1,
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert len(payload["lake_obstacles"]) == 3
    assert all(obstacle["bounds"] for obstacle in payload["lake_obstacles"])
