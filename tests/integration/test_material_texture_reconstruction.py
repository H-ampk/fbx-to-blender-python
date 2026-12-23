import json
import os
import shutil
from pathlib import Path

import pytest

from fbx_to_blender_python.blender_cli import run_blender, run_blender_python
from fbx_to_blender_python.generators import PythonScriptGenerator
from fbx_to_blender_python.serialization import scene_from_json

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = ROOT / "tests" / "integration"
EXTRACTION = INTEGRATION / "material_extraction_harness.py"
RECONSTRUCTION = INTEGRATION / "material_reconstruction_harness.py"
RELOAD = INTEGRATION / "material_reload_harness.py"
TOLERANCE = 1e-4

MATERIAL_WARNINGS = (
    "MATERIAL_NODE_UNSUPPORTED",
    "MATERIAL_SOCKET_NOT_FOUND",
    "MATERIAL_LINK_NOT_RESTORED",
    "TEXTURE_FILE_NOT_FOUND",
    "TEXTURE_SOURCE_UNSUPPORTED",
    "TEXTURE_EMBED_FAILED",
    "TEXTURE_RESTORE_FAILED",
    "COLORSPACE_UNSUPPORTED",
    "MATERIAL_PARTIAL_RECONSTRUCTION",
    "MATERIAL_NODE_SETTING_NOT_RESTORED",
    "MATERIAL_SOCKET_VALUE_NOT_RESTORED",
    "MATERIAL_SLOT_NOT_RESTORED",
    "MATERIALS_NOT_RESTORED",
)


def _extract(blender, folder: Path, *, mode: str, kind: str, fbx: Path | None = None, export: Path | None = None, embed: bool = False, extra=(), env=None):
    ir_path = folder / f"{kind}.{mode}.ir.json"
    snapshot_path = folder / f"{kind}.{mode}.snapshot.json"
    args = ["--mode", mode, "--kind", kind, "--folder", str(folder / "images"), "--ir", str(ir_path), "--snapshot", str(snapshot_path)]
    if fbx is not None:
        args += ["--fbx", str(fbx)]
    if export is not None:
        args += ["--export", str(export)]
    if embed:
        args.append("--embed")
    args += list(extra)
    completed = run_blender_python(EXTRACTION, args, executable=blender, timeout=600, env=env)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    scene = scene_from_json(ir_path.read_text(encoding="utf-8"))
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    return scene, snapshot


def _isolated_env(**extra) -> dict[str, str]:
    env = {"PYTHONPATH": "", "PYTHONSAFEPATH": "1", "PYTHONNOUSERSITE": "1"}
    env.update(extra)
    return env


def _reconstruct(blender, tmp_path: Path, scene, *, timed: bool = False, blend: Path | None = None, existing: bool = False, skip_pixels: bool = False):
    generated_dir = tmp_path / "generated"
    generated = PythonScriptGenerator().write(scene, generated_dir / "model.py")
    source = generated.read_text(encoding="utf-8")
    for token in ("fbx_to_blender_python", "import_scene", "fbx_import", ".fbx", ".json", "open("):
        assert token not in source
    isolated = tmp_path / "isolated"
    isolated.mkdir()
    target = isolated / "model.py"
    shutil.copyfile(generated, target)
    shutil.rmtree(generated_dir)
    report_path = tmp_path / "report.json"
    env = _isolated_env(MATERIAL_GENERATED=str(target), MATERIAL_REPORT=str(report_path))
    if timed:
        env["MATERIAL_TIMED"] = "1"
    if skip_pixels:
        env["MATERIAL_SKIP_PIXELS"] = "1"
    if blend is not None:
        env["MATERIAL_BLEND"] = str(blend)
    args = ["--background", "--factory-startup", "--python-exit-code", "1"]
    if existing:
        args += ["--python-expr", "import bpy; bpy.data.materials.new('SolidMat'); bpy.data.images.new('base.png', 1, 1)"]
    else:
        args += ["--python-expr", "import bpy; bpy.ops.wm.read_factory_settings(use_empty=True)"]
    args += ["--python", str(RECONSTRUCTION)]
    completed = run_blender(args, executable=blender, timeout=600, env=env, cwd=isolated)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["tool_imported"] is False
    assert report["cwd_files"] == ["model.py"]
    assert report["temp_leftovers"] == []
    return report, completed.stdout + completed.stderr, source


def _direct(blender, tmp_path: Path, kind: str, **kwargs):
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, snapshot = _extract(blender, source_dir, mode="direct", kind=kind)
    shutil.rmtree(source_dir)
    report, stdout, source = _reconstruct(blender, tmp_path, scene, **kwargs)
    return scene, snapshot, report, stdout, source


def _max_error(left, right) -> float:
    if isinstance(left, list):
        assert isinstance(right, list) and len(left) == len(right)
        return max((_max_error(a, b) for a, b in zip(left, right)), default=0.0)
    if isinstance(left, bool) or isinstance(right, bool) or isinstance(left, str):
        assert left == right
        return 0.0
    return abs(float(left) - float(right))


def compare(source: dict, rebuilt: dict, *, check_names: bool = True) -> dict:
    summary = {"max_socket_error": 0.0, "max_pixel_error": 0.0, "max_ramp_error": 0.0, "max_location_error": 0.0}
    assert set(source["object_slots"]) == set(rebuilt["object_slots"])
    assert source["object_slots"] == rebuilt["object_slots"]
    for name, info in source["meshes"].items():
        other = rebuilt["meshes"][name]
        assert other["slots"] == info["slots"]
        assert other["indices"] == info["indices"]
        assert other["mesh_group"] == info["mesh_group"]
    assert set(source["materials"]) == set(rebuilt["materials"])
    for key, material in source["materials"].items():
        other = rebuilt["materials"][key]
        if check_names:
            assert other["name"] == material["name"]
        assert _max_error(material["diffuse_color"], other["diffuse_color"]) <= TOLERANCE
        assert abs(material["metallic"] - other["metallic"]) <= TOLERANCE
        assert abs(material["roughness"] - other["roughness"]) <= TOLERANCE
        assert other["use_backface_culling"] == material["use_backface_culling"]
        assert other["surface_render_method"] == material["surface_render_method"]
        left_nodes = {node["name"]: node for node in material["nodes"]}
        right_nodes = {node["name"]: node for node in other["nodes"]}
        assert set(left_nodes) == set(right_nodes)
        for node_name, node in left_nodes.items():
            twin = right_nodes[node_name]
            assert twin["type"] == node["type"]
            assert twin["label"] == node["label"]
            assert twin["mute"] == node["mute"]
            assert twin["parent"] == node["parent"]
            assert twin.get("image") == node.get("image")
            assert twin["settings"] == node["settings"]
            location = _max_error(node["location"], twin["location"])
            summary["max_location_error"] = max(summary["max_location_error"], location)
            assert location <= TOLERANCE
            for direction in ("inputs", "outputs"):
                assert [s["identifier"] for s in twin[direction]] == [s["identifier"] for s in node[direction]]
                for a, b in zip(node[direction], twin[direction]):
                    if "value" in a:
                        error = _max_error(a["value"], b["value"])
                        summary["max_socket_error"] = max(summary["max_socket_error"], error)
                        assert error <= TOLERANCE, (node_name, a, b)
            if "ramp" in node:
                assert twin["ramp"]["interpolation"] == node["ramp"]["interpolation"]
                assert twin["ramp"]["color_mode"] == node["ramp"]["color_mode"]
                error = _max_error(node["ramp"]["elements"], twin["ramp"]["elements"])
                summary["max_ramp_error"] = max(summary["max_ramp_error"], error)
                assert error <= TOLERANCE
        assert sorted(map(tuple, other["links"])) == sorted(map(tuple, material["links"]))
    assert set(source["images"]) == set(rebuilt["images"])
    for key, image in source["images"].items():
        other = rebuilt["images"][key]
        if check_names:
            assert other["name"] == image["name"]
        assert other["size"] == image["size"]
        assert other["colorspace"] == image["colorspace"]
        if image["source"] == "GENERATED" and image["alpha_mode"] == "STRAIGHT" and other["alpha_mode"] == "CHANNEL_PACKED":
            summary["alpha_adjusted"] = summary.get("alpha_adjusted", 0) + 1
        else:
            assert other["alpha_mode"] == image["alpha_mode"]
        assert other["packed"] is True
        assert other["filepath"].startswith("//")
        if image["packed_sha256"] is not None:
            assert other["packed_sha256"] == image["packed_sha256"]
        error = _max_error(image["pixels"], other["pixels"])
        summary["max_pixel_error"] = max(summary["max_pixel_error"], error)
        assert error <= TOLERANCE, image["name"]
    return summary


def _record(name: str, summary: dict) -> None:
    print(f"MATERIAL {name} {json.dumps(summary)}")
    target = os.environ.get("MATERIAL_REPORT_FILE")
    if target:
        path = Path(target)
        payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        payload[name] = summary
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def _clean(stdout: str) -> None:
    for code in MATERIAL_WARNINGS:
        assert code not in stdout, code


def test_solid_principled_material(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, stdout, _ = _direct(blender_executable, tmp_path, "solid")
    _clean(stdout)
    summary = compare(snapshot, report)
    material = scene.materials[0]
    assert material.use_backface_culling is True
    assert material.nodes_enabled is True
    assert abs(material.metallic - 0.3) <= TOLERANCE
    _record("solid", summary)


def test_slots_shared_mesh_and_object_links(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, stdout, _ = _direct(blender_executable, tmp_path, "slots")
    _clean(stdout)
    summary = compare(snapshot, report)
    mesh = next(item for item in scene.meshes if item.name == "SlotMesh")
    assert [slot.material_id is None for slot in mesh.material_slots] == [False, True, False, False]
    assert mesh.material_slots[0].material_id == mesh.material_slots[3].material_id
    assert mesh.material_indices == [0, 1, 2, 3]
    second = next(obj for obj in scene.objects if obj.name == "SlotB")
    assert [slot.link for slot in second.material_slot_bindings] == ["DATA", "OBJECT", "OBJECT", "DATA"]
    assert report["meshes"]["SlotA"]["mesh_group"] == report["meshes"]["SlotB"]["mesh_group"]
    assert report["meshes"]["SlotC"]["slots"][0] == report["meshes"]["SlotA"]["slots"][2]
    _record("slots", summary)


def test_texture_maps_and_colorspaces(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, stdout, _ = _direct(blender_executable, tmp_path, "textures")
    _clean(stdout)
    summary = compare(snapshot, report)
    spaces = {texture.name: texture.color_space for texture in scene.textures}
    assert spaces["base.png"] == "sRGB"
    assert spaces["normal.png"] == "Non-Color"
    assert spaces["metal.png"] == "Non-Color"
    assert spaces["rough.png"] == "Linear Rec.709"
    assert spaces["alpha.png"] == "Non-Color"
    assert all(texture.source_type == "EXTERNAL_FILE" for texture in scene.textures)
    assert all(texture.relative_path == texture.name for texture in scene.textures)
    roles = {reference.role for reference in scene.materials[0].texture_references}
    assert {"BASE_COLOR", "NORMAL", "METALLIC", "ROUGHNESS", "EMISSION", "ALPHA"} <= roles
    _record("textures", summary)


def test_shader_nodes(blender_executable, tmp_path: Path) -> None:
    _, snapshot, report, stdout, _ = _direct(blender_executable, tmp_path, "nodes")
    _clean(stdout)
    summary = compare(snapshot, report)
    types = {node["type"] for node in next(iter(report["materials"].values()))["nodes"]}
    assert {
        "ShaderNodeTexCoord", "ShaderNodeUVMap", "ShaderNodeRGB", "ShaderNodeValue", "ShaderNodeMath",
        "ShaderNodeValToRGB", "ShaderNodeVertexColor", "ShaderNodeMix", "ShaderNodeCombineColor",
        "ShaderNodeAttribute", "ShaderNodeBump", "NodeFrame",
    } <= types
    _record("nodes", summary)


def test_shared_and_generated_images(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, stdout, source = _direct(blender_executable, tmp_path, "shared")
    _clean(stdout)
    summary = compare(snapshot, report)
    assert len(scene.textures) == 5
    by_name = {texture.name: texture for texture in scene.textures}
    shared = by_name["shared.png"]
    variant = by_name["shared.png.001"]
    packed = by_name["shared.png.002"]
    assert shared.payload_id == variant.payload_id == packed.payload_id
    assert variant.color_space == "Non-Color" and variant.alpha_mode == "PREMUL"
    assert packed.source_type == "PACKED"
    assert by_name["Generated"].source_type == "GENERATED"
    assert by_name["GeneratedFloat"].is_float is True
    assert len(scene.image_payloads) == 3
    # 生成スクリプトにも同じペイロードは 1 回だけ埋め込む。
    assert source.count("'sha256':") == 3
    _record("shared", summary)


def test_missing_and_unsupported_images_are_reported(blender_executable, tmp_path: Path) -> None:
    scene, _, report, stdout, _ = _direct(blender_executable, tmp_path, "missing")
    statuses = {texture.name: texture.status for texture in scene.textures}
    assert statuses["lost.png"] == "MISSING"
    assert statuses["seq"] == "UNSUPPORTED"
    assert "TEXTURE_FILE_NOT_FOUND" in stdout
    assert "TEXTURE_SOURCE_UNSUPPORTED" in stdout
    assert "MATERIAL_PARTIAL_RECONSTRUCTION" in stdout
    assert len(report["materials"]) == 1


def test_unsupported_node_is_reported(blender_executable, tmp_path: Path) -> None:
    scene, _, report, stdout, _ = _direct(blender_executable, tmp_path, "unsupported")
    codes = {item.code for item in scene.diagnostics}
    assert "MATERIAL_NODE_UNSUPPORTED" in codes
    assert "MATERIAL_UV_MAP_NOT_FOUND" in codes
    assert "MATERIAL_COLOR_ATTRIBUTE_NOT_FOUND" in codes
    assert "MATERIAL_NODE_UNSUPPORTED" in stdout
    assert "MATERIAL_LINK_NOT_RESTORED" in stdout
    assert "MATERIAL_PARTIAL_RECONSTRUCTION" in stdout
    nodes = next(iter(report["materials"].values()))["nodes"]
    assert "ShaderNodeTexNoise" not in {node["type"] for node in nodes}
    uv = next(node for node in nodes if node["type"] == "ShaderNodeUVMap")
    assert uv["settings"]["uv_map"] == "NoSuchUV"


def test_existing_scene_is_preserved(blender_executable, tmp_path: Path) -> None:
    _, snapshot, report, stdout, _ = _direct(blender_executable, tmp_path, "solid", existing=True)
    assert "SolidMat" in report["existing_materials"]
    assert "MATERIAL_RENAMED" in stdout
    compare(snapshot, report, check_names=False)


def test_saved_blend_keeps_packed_images(blender_executable, tmp_path: Path) -> None:
    blend = tmp_path / "rebuilt.blend"
    _, snapshot, report, stdout, _ = _direct(blender_executable, tmp_path, "shared", blend=blend)
    _clean(stdout)
    assert blend.is_file()
    shutil.rmtree(tmp_path / "isolated")
    reload_path = tmp_path / "reload.json"
    completed = run_blender(
        ["--background", "--factory-startup", "--python-exit-code", "1", str(blend), "--python", str(RELOAD)],
        executable=blender_executable,
        timeout=300,
        env=_isolated_env(MATERIAL_REPORT=str(reload_path)),
        cwd=tmp_path,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    reloaded = json.loads(reload_path.read_text(encoding="utf-8"))
    summary = compare(snapshot, reloaded)
    assert all(reloaded["has_data"].values())
    _record("reload", summary)


def _fbx_losses(direct: dict, imported: dict) -> dict:
    losses: dict[str, list[str]] = {}
    if len(direct["materials"]) != len(imported["materials"]):
        losses["materials"] = [f"{len(direct['materials'])} -> {len(imported['materials'])}"]
    for name, slots in direct["object_slots"].items():
        other = imported["object_slots"].get(name)
        if other is None:
            losses.setdefault(name, []).append("object_missing")
            continue
        if [slot[0] for slot in slots] != [slot[0] for slot in other]:
            losses.setdefault(name, []).append("slot_links")
        if len(slots) != len(other):
            losses.setdefault(name, []).append("slot_count")
        if direct["meshes"][name]["indices"] != imported["meshes"][name]["indices"]:
            losses.setdefault(name, []).append("material_indices")
    before = sorted(node["type"] for m in direct["materials"].values() for node in m["nodes"])
    after = sorted(node["type"] for m in imported["materials"].values() for node in m["nodes"])
    if before != after:
        losses["nodes"] = ["node_types_changed"]
    return losses


@pytest.mark.parametrize("kind,embed", [("solid", False), ("slots", False), ("textures", False), ("textures", True), ("nodes", False)])
def test_fbx_materials_are_reconstructed(blender_executable, tmp_path: Path, kind: str, embed: bool) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    fbx = source_dir / f"{kind}.fbx"
    _, direct = _extract(blender_executable, source_dir, mode="direct", kind=kind, export=fbx, embed=embed)
    scene, imported = _extract(blender_executable, source_dir, mode="fbx", kind=kind, fbx=fbx)
    losses = _fbx_losses(direct, imported)
    if embed:
        assert scene.textures
        assert all(texture.source_type == "FBX_EMBEDDED" for texture in scene.textures)
    shutil.rmtree(source_dir)
    report, stdout, _ = _reconstruct(blender_executable, tmp_path, scene)
    summary = compare(imported, report)
    if kind != "nodes":
        _clean(stdout)
    summary["fbx_losses"] = losses
    summary["unsupported_nodes"] = sorted({node.node_type for m in scene.materials for node in (m.nodes or []) if not node.supported})
    _record(f"fbx-{kind}{'-embed' if embed else ''}", summary)


@pytest.mark.parametrize(
    "label,sizes,shared",
    [
        ("512", "512", 1),
        ("1024", "1024", 1),
        ("2048", "2048", 1),
        ("4096", "4096", 1),
        ("multi", "512,1024,2048", 1),
        ("shared", "1024", 4),
    ],
)
def test_texture_performance(blender_executable, tmp_path: Path, label: str, sizes: str, shared: int) -> None:
    import time
    import tracemalloc

    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, snapshot = _extract(
        blender_executable,
        source_dir,
        mode="direct",
        kind="perf",
        extra=["--sizes", sizes, "--shared", str(shared)],
        env={"MATERIAL_SKIP_PIXELS": "1"},
    )
    shutil.rmtree(source_dir)
    image_bytes = sum(payload.size_bytes for payload in scene.image_payloads)
    assert len(scene.image_payloads) == len(sizes.split(","))
    assert len(scene.textures) == len(sizes.split(","))

    tracemalloc.start()
    started = time.perf_counter()
    source = PythonScriptGenerator().generate(scene)
    generation_seconds = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    generated_bytes = len(source.encode("utf-8"))
    del source

    report, stdout, _ = _reconstruct(blender_executable, tmp_path, scene, timed=True, skip_pixels=True)
    _clean(stdout)
    assert len(report["images"]) == len(scene.textures)
    assert all(image["packed"] for image in report["images"].values())
    _record(
        f"perf-{label}",
        {
            "sizes": sizes,
            "materials": len(scene.materials),
            "images": len(scene.textures),
            "payloads": len(scene.image_payloads),
            "image_bytes": image_bytes,
            "extraction_seconds": snapshot["extraction_seconds"],
            "generation_seconds": generation_seconds,
            "generated_bytes": generated_bytes,
            "generation_peak_bytes": peak,
            "reconstruction_seconds": report["perf"]["execution_seconds"],
            "reconstruction_peak_bytes": report["perf"]["tracemalloc_peak_bytes"],
            "reconstruction_rss_before_bytes": report["perf"]["rss_before_bytes"],
            "reconstruction_rss_after_bytes": report["perf"]["rss_after_bytes"],
        },
    )

