import json
from pathlib import Path

from fbx_to_blender_python.blender_cli import run_blender_python
from fbx_to_blender_python.serialization import scene_from_json
from fbx_to_blender_python.validator import validate_scene


ROOT = Path(__file__).resolve().parents[2]
GENERATE_SCRIPT = ROOT / "tests" / "fixtures" / "generate_mesh_models.py"
HARNESS_SCRIPT = ROOT / "tests" / "integration" / "extraction_harness.py"
MAIN_SCRIPT = ROOT / "main.py"
TOLERANCE = 1e-4


def _almost_equal_seq(left, right) -> None:
    assert len(left) == len(right)
    for lv, rv in zip(left, right):
        if isinstance(lv, (list, tuple)):
            _almost_equal_seq(lv, rv)
        else:
            assert abs(float(lv) - float(rv)) <= TOLERANCE


def _run_harness(
    blender_executable,
    tmp_path: Path,
    *,
    mode: str,
    kind: str | None = None,
    fbx: Path | None = None,
    repeat_import: int = 1,
    measure: bool = False,
    timeout: float | None = 120,
) -> tuple[dict, dict, dict]:
    ir_path = tmp_path / f"{mode}_{kind or 'fbx'}_{repeat_import}.json"
    snapshot_path = tmp_path / f"{mode}_{kind or 'fbx'}_{repeat_import}_snapshot.json"
    args = ["--mode", mode, "--ir", str(ir_path), "--snapshot", str(snapshot_path)]
    if kind:
        args.extend(["--kind", kind])
    if fbx is not None:
        args.extend(["--fbx", str(fbx)])
    if repeat_import != 1:
        args.extend(["--repeat-import", str(repeat_import)])
    if measure:
        args.append("--measure")
    completed = run_blender_python(
        HARNESS_SCRIPT,
        args,
        executable=blender_executable,
        timeout=timeout,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    payload_line = [line for line in completed.stdout.splitlines() if line.startswith("{")][-1]
    payload = json.loads(payload_line)
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    scene = scene_from_json(ir_path.read_text(encoding="utf-8"))
    return payload, snapshot, scene


def _generate_fbx(blender_executable, tmp_path: Path, kind: str) -> Path:
    output = tmp_path / f"{kind}.fbx"
    completed = run_blender_python(
        GENERATE_SCRIPT,
        ["--kind", kind, "--output", str(output)],
        executable=blender_executable,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output.is_file()
    return output


def _compare_extracted(snapshot: dict, scene) -> None:
    objects_by_name = {obj.name: obj for obj in scene.objects}
    meshes_by_id = {mesh.mesh_id: mesh for mesh in scene.meshes}
    assert len(scene.objects) == snapshot["object_count"]
    mesh_groups: dict[int, str] = {}
    for item in snapshot["objects"]:
        extracted = objects_by_name[item["name"]]
        assert extracted.original_type == item["type"] or extracted.object_type == item["type"]
        if item["parent_name"] is None:
            assert extracted.parent_id is None
        else:
            parent = objects_by_name[item["parent_name"]]
            assert extracted.parent_id == parent.object_id
        _almost_equal_seq(extracted.transform.location, item["location"])
        assert extracted.transform.rotation_mode == item["rotation_mode"]
        _almost_equal_seq(extracted.transform.rotation_euler, item["rotation_euler"])
        _almost_equal_seq(extracted.transform.rotation_quaternion, item["rotation_quaternion"])
        _almost_equal_seq(extracted.transform.rotation_axis_angle, item["rotation_axis_angle"])
        _almost_equal_seq(extracted.transform.scale, item["scale"])
        _almost_equal_seq(extracted.transform.matrix_local, item["matrix_local"])
        _almost_equal_seq(extracted.transform.matrix_world, item["matrix_world"])
        _almost_equal_seq(extracted.transform.matrix_parent_inverse, item["matrix_parent_inverse"])
        if item["mesh"] is None:
            continue
        mesh = meshes_by_id[extracted.data_id]
        source = item["mesh"]
        assert len(mesh.vertices) == len(source["vertices"])
        assert len(mesh.edges) == len(source["edges"])
        assert len(mesh.faces) == len(source["faces"])
        for extracted_vertex, source_vertex in zip(mesh.vertices, source["vertices"]):
            _almost_equal_seq(extracted_vertex, source_vertex)
        assert [list(edge) for edge in mesh.edges] == source["edges"]
        assert mesh.faces == source["faces"]
        assert mesh.smooth_flags == source["smooth_flags"]
        group = item["mesh_group"]
        if group in mesh_groups:
            assert extracted.data_id == mesh_groups[group]
        else:
            mesh_groups[group] = extracted.data_id
    assert validate_scene(scene).ok


def test_direct_basic_shapes(blender_executable, tmp_path: Path) -> None:
    for kind in ("cube", "sphere", "plane", "triangle", "quad", "ngon"):
        payload, snapshot, scene = _run_harness(
            blender_executable, tmp_path, mode="direct", kind=kind
        )
        assert payload["ok"] is True
        _compare_extracted(snapshot, scene)
        mesh = scene.meshes[0]
        if kind == "triangle":
            assert mesh.faces == [[0, 1, 2]]
        if kind == "quad":
            assert len(mesh.faces[0]) == 4
        if kind == "ngon":
            assert len(mesh.faces[0]) == 5


def test_direct_isolated_and_empty_meshes(blender_executable, tmp_path: Path) -> None:
    _, snapshot, scene = _run_harness(
        blender_executable, tmp_path, mode="direct", kind="isolated_verts"
    )
    _compare_extracted(snapshot, scene)
    assert len(scene.meshes[0].vertices) == 4
    assert scene.meshes[0].vertices[-1] == (3.0, 3.0, 3.0)

    _, snapshot, scene = _run_harness(
        blender_executable, tmp_path, mode="direct", kind="isolated_edges"
    )
    _compare_extracted(snapshot, scene)
    assert [3, 4] in [list(edge) for edge in scene.meshes[0].edges] or [4, 3] in [
        list(edge) for edge in scene.meshes[0].edges
    ]

    _, snapshot, scene = _run_harness(blender_executable, tmp_path, mode="direct", kind="empty")
    _compare_extracted(snapshot, scene)
    assert scene.meshes[0].vertices == []
    assert scene.meshes[0].faces == []


def test_direct_structure_and_sharing(blender_executable, tmp_path: Path) -> None:
    _, snapshot, scene = _run_harness(blender_executable, tmp_path, mode="direct", kind="multi")
    _compare_extracted(snapshot, scene)
    assert len(scene.objects) == 2
    assert len(scene.meshes) == 2

    _, snapshot, scene = _run_harness(blender_executable, tmp_path, mode="direct", kind="parent")
    _compare_extracted(snapshot, scene)
    child = next(obj for obj in scene.objects if obj.name == "ChildCube")
    parent = next(obj for obj in scene.objects if obj.name == "ParentCube")
    assert child.parent_id == parent.object_id

    _, snapshot, scene = _run_harness(blender_executable, tmp_path, mode="direct", kind="shared")
    _compare_extracted(snapshot, scene)
    data_ids = {obj.data_id for obj in scene.objects if obj.object_type == "MESH"}
    assert len(scene.meshes) == 1
    assert len(data_ids) == 1

    _, snapshot, scene = _run_harness(
        blender_executable, tmp_path, mode="direct", kind="independent_same_shape"
    )
    _compare_extracted(snapshot, scene)
    data_ids = {obj.data_id for obj in scene.objects if obj.object_type == "MESH"}
    assert len(scene.meshes) == 2
    assert len(data_ids) == 2
    assert scene.meshes[0].vertices == scene.meshes[1].vertices


def test_direct_names_and_transforms(blender_executable, tmp_path: Path) -> None:
    _, snapshot, scene = _run_harness(blender_executable, tmp_path, mode="direct", kind="japanese")
    _compare_extracted(snapshot, scene)
    assert scene.objects[0].name == "立方体オブジェクト"
    assert scene.meshes[0].name == "立方体メッシュ"

    _, snapshot, scene = _run_harness(blender_executable, tmp_path, mode="direct", kind="suffix")
    _compare_extracted(snapshot, scene)
    assert scene.objects[0].name == "Cube.001"

    for kind in ("transforms", "quaternion", "negative_scale", "nonuniform", "parent_transform"):
        _, snapshot, scene = _run_harness(blender_executable, tmp_path, mode="direct", kind=kind)
        _compare_extracted(snapshot, scene)
        if kind == "quaternion":
            assert scene.objects[0].transform.rotation_mode == "QUATERNION"
        if kind == "negative_scale":
            assert scene.objects[0].transform.scale[0] < 0
        if kind == "parent_transform":
            child = next(obj for obj in scene.objects if obj.name == "ChildXform")
            assert child.transform.location[2] == 2.0
            mesh = next(mesh for mesh in scene.meshes if mesh.mesh_id == child.data_id)
            assert mesh.vertices[0] == (-1.0, -1.0, -1.0)


def test_direct_smooth_and_unsupported(blender_executable, tmp_path: Path) -> None:
    _, snapshot, scene = _run_harness(blender_executable, tmp_path, mode="direct", kind="smooth")
    _compare_extracted(snapshot, scene)
    assert True in scene.meshes[0].smooth_flags
    assert False in scene.meshes[0].smooth_flags

    _, snapshot, scene = _run_harness(
        blender_executable, tmp_path, mode="direct", kind="unsupported"
    )
    _compare_extracted(snapshot, scene)
    types = {obj.object_type for obj in scene.objects}
    assert {"MESH", "ARMATURE", "CAMERA", "LIGHT"} <= types
    assert scene.meshes[0].uv_layers
    assert scene.meshes[0].unsupported["uv_layers"]["present"] is True
    assert scene.meshes[0].unsupported["uv_layers"]["status"] == "EXTRACTED"
    codes = {item.code for item in scene.diagnostics}
    assert "UV_NOT_EXTRACTED" not in codes
    assert "ARMATURE_DETAILS_NOT_EXTRACTED" not in codes
    assert "MODIFIERS_NOT_APPLIED" in codes
    armature = next(obj for obj in scene.objects if obj.object_type == "ARMATURE")
    assert armature.data_id is not None
    assert scene.armatures[0].extracted is True
    assert scene.armatures[0].bones
    assert scene.armatures[0].unsupported["bones"]["present"] is True
    assert scene.armatures[0].unsupported["bones"]["status"] == "EXTRACTED"


def test_fbx_cube_matches_imported_blender_data(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "cube")
    payload, snapshot, scene = _run_harness(
        blender_executable, tmp_path, mode="fbx", kind="cube", fbx=fbx_path
    )
    assert payload["ok"] is True
    _compare_extracted(snapshot, scene)
    assert scene.objects[0].name == "Cube"
    assert len(scene.meshes[0].vertices) == 8
    assert len(scene.meshes[0].faces) == 6


def test_fbx_parent_and_japanese_and_transforms(blender_executable, tmp_path: Path) -> None:
    for kind in ("parent", "japanese", "transforms", "quaternion", "multi"):
        fbx_path = _generate_fbx(blender_executable, tmp_path, kind)
        _, snapshot, scene = _run_harness(
            blender_executable, tmp_path, mode="fbx", kind=kind, fbx=fbx_path
        )
        _compare_extracted(snapshot, scene)


def test_fbx_repeat_import_keeps_suffix_and_ids(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "cube")
    first_payload, _, first_scene = _run_harness(
        blender_executable, tmp_path, mode="fbx", kind="cube", fbx=fbx_path, repeat_import=1
    )
    second_payload, second_snapshot, second_scene = _run_harness(
        blender_executable, tmp_path, mode="fbx", kind="cube-repeat", fbx=fbx_path, repeat_import=2
    )
    _compare_extracted(second_snapshot, second_scene)
    assert first_scene.objects[0].name == "Cube"
    assert second_scene.objects[0].name != "Cube" or second_scene.objects[0].name.endswith(".001")
    assert first_payload["perf"]["ids"]["objects"] == ["object-0000"]
    again_dir = tmp_path / "again"
    again_dir.mkdir()
    again_payload, _, again_scene = _run_harness(
        blender_executable, again_dir, mode="fbx", kind="cube-again", fbx=fbx_path
    )
    assert again_scene.objects[0].object_id == first_scene.objects[0].object_id
    assert again_scene.meshes[0].mesh_id == first_scene.meshes[0].mesh_id
    assert again_payload["perf"]["ids"] == first_payload["perf"]["ids"]
    assert second_payload["ok"] is True


def test_cli_writes_validated_json(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "cube")
    output = tmp_path / "cube_ir.json"
    completed = run_blender_python(
        MAIN_SCRIPT,
        ["--input", str(fbx_path), "--output-ir", str(output)],
        executable=blender_executable,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    scene = scene_from_json(output.read_text(encoding="utf-8"))
    assert validate_scene(scene).ok
    assert scene.meshes[0].vertices
    assert "wrote_ir:" in completed.stdout


def test_cli_output_json_suffix(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "triangle")
    output = tmp_path / "triangle.json"
    completed = run_blender_python(
        MAIN_SCRIPT,
        ["--input", str(fbx_path), "--output", str(output)],
        executable=blender_executable,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    scene = scene_from_json(output.read_text(encoding="utf-8"))
    assert len(scene.meshes[0].faces[0]) == 3


def test_large_mesh_performance(blender_executable, tmp_path: Path) -> None:
    payload, snapshot, scene = _run_harness(
        blender_executable,
        tmp_path,
        mode="direct",
        kind="large",
        measure=True,
        timeout=180,
    )
    _compare_extracted(snapshot, scene)
    perf = payload["perf"]
    assert perf["vertex_count"] == 201 * 201
    assert perf["face_count"] == 200 * 200
    assert perf["elapsed_seconds"] >= 0.0
    assert perf["json_bytes"] > 0
    report = tmp_path / "direct_large_1.perf.json"
    assert report.is_file()
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert saved["vertex_count"] == perf["vertex_count"]
    print(
        "PERF "
        f"vertices={perf['vertex_count']} edges={perf['edge_count']} faces={perf['face_count']} "
        f"seconds={perf['elapsed_seconds']:.4f} json_bytes={perf['json_bytes']} "
        f"peak_memory={perf['memory_peak_bytes']}"
    )
