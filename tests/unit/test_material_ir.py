import base64
import copy
import hashlib
import json

import pytest

from fbx_to_blender_python.generators import GenerationError, PythonScriptGenerator
from fbx_to_blender_python.generators.script import collect_diagnostics
from fbx_to_blender_python.schema import (
    ImagePayloadData,
    MaterialData,
    MaterialSlotData,
    MeshData,
    ObjectData,
    SceneData,
    ShaderLinkData,
    ShaderNodeData,
    ShaderSocketData,
    TextureData,
)
from fbx_to_blender_python.serialization import scene_from_dict, scene_from_json, scene_to_dict, scene_to_json
from fbx_to_blender_python.validator import validate_scene

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _payload(raw: bytes = PNG, payload_id: str = "payload-0000", encoding: str = "ORIGINAL_BYTES") -> ImagePayloadData:
    return ImagePayloadData(
        payload_id=payload_id,
        sha256=hashlib.sha256(raw).hexdigest(),
        data=base64.b64encode(raw).decode("ascii"),
        size_bytes=len(raw),
        encoding=encoding,
        file_format="PNG",
    )


def _socket(index, identifier, value=None, kind="VALUE"):
    return ShaderSocketData(index=index, name=identifier, identifier=identifier, socket_type=kind, default_value=value, has_value=value is not None)


def material_scene() -> SceneData:
    bsdf = ShaderNodeData(
        node_id="node-0000",
        node_type="ShaderNodeBsdfPrincipled",
        name="Principled BSDF",
        location=(0.0, 0.0),
        inputs=[_socket(0, "Base Color", [0.8, 0.8, 0.8, 1.0], "RGBA"), _socket(1, "Metallic", 0.0)],
        outputs=[_socket(0, "BSDF", None, "SHADER")],
    )
    tex = ShaderNodeData(
        node_id="node-0001",
        node_type="ShaderNodeTexImage",
        name="Image Texture",
        location=(-300.0, 0.0),
        inputs=[_socket(0, "Vector", [0.0, 0.0, 0.0], "VECTOR")],
        outputs=[_socket(0, "Color", None, "RGBA")],
        properties={"interpolation": "Linear", "extension": "REPEAT"},
        texture_id="texture-0000",
    )
    out = ShaderNodeData(
        node_id="node-0002",
        node_type="ShaderNodeOutputMaterial",
        name="Material Output",
        location=(300.0, 0.0),
        inputs=[_socket(0, "Surface", None, "SHADER")],
        properties={"target": "ALL", "is_active_output": True},
    )
    material = MaterialData(
        material_id="material-0000",
        name="Mat'\"\n",
        viewport_color=(0.5, 0.5, 0.5, 1.0),
        viewport_metallic=0.0,
        viewport_roughness=0.5,
        nodes_enabled=True,
        use_backface_culling=False,
        render_settings={"surface_render_method": "DITHERED"},
        nodes=[bsdf, tex, out],
        links=[
            ShaderLinkData("node-0001", "node-0000", "Color", "Base Color", "Color", "Base Color", 0, 0, "RGBA", "RGBA"),
            ShaderLinkData("node-0000", "node-0002", "BSDF", "Surface", "BSDF", "Surface", 0, 0, "SHADER", "SHADER"),
        ],
        active_output_node_id="node-0002",
    )
    texture = TextureData(
        texture_id="texture-0000",
        name="tex.png",
        file_format="PNG",
        color_space="sRGB",
        width=2,
        height=2,
        source_type="EXTERNAL_FILE",
        relative_path="tex.png",
        alpha_mode="STRAIGHT",
        channels=4,
        bit_depth=8,
        is_float=False,
        payload_id="payload-0000",
        status="AVAILABLE",
    )
    mesh = MeshData(
        mesh_id="mesh-0000",
        name="Mesh",
        vertices=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
        faces=[[0, 1, 2]],
        material_indices=[1],
        smooth_flags=[False],
        material_slots=[MaterialSlotData("DATA", None), MaterialSlotData("DATA", "material-0000")],
    )
    obj = ObjectData(
        object_id="object-0000",
        name="Obj",
        object_type="MESH",
        data_id="mesh-0000",
        material_slot_bindings=[MaterialSlotData("OBJECT", "material-0000"), MaterialSlotData("DATA", "material-0000")],
    )
    return SceneData(objects=[obj], meshes=[mesh], materials=[material], textures=[texture], image_payloads=[_payload()])


def _codes(scene: SceneData) -> set[str]:
    return {issue.code for issue in validate_scene(scene).issues}


def test_material_ir_round_trip() -> None:
    scene = material_scene()
    restored = scene_from_json(scene_to_json(scene))
    assert restored == scene
    assert validate_scene(restored).ok


def test_legacy_json_without_material_fields_loads() -> None:
    payload = scene_to_dict(material_scene())
    payload.pop("image_payloads")
    for key in ("nodes", "links", "viewport_color", "render_settings", "nodes_enabled", "active_output_node_id"):
        payload["materials"][0].pop(key)
    payload["meshes"][0].pop("material_slots")
    payload["meshes"][0]["material_indices"] = [0]
    payload["objects"][0].pop("material_slot_bindings")
    for key in ("payload_id", "status", "alpha_mode", "channels", "bit_depth"):
        payload["textures"][0].pop(key)
    scene = scene_from_dict(json.loads(json.dumps(payload)))
    assert scene.materials[0].nodes is None
    assert scene.meshes[0].material_slots is None
    assert scene.image_payloads == []
    codes = [item.code for item in collect_diagnostics(scene)]
    assert "MATERIALS_NOT_RESTORED" in codes
    source = PythonScriptGenerator().generate(scene)
    assert "def create_images" not in source


def test_generated_material_script_is_standalone() -> None:
    source = PythonScriptGenerator().generate(material_scene())
    compile(source, "<generated>", "exec")
    for name in ("create_images", "create_materials", "restore_material_nodes", "restore_material_links", "restore_materials"):
        assert f"def {name}(" in source
    for token in ("fbx_to_blender_python", "import_scene", ".fbx", ".json", "open(", ".remove(", "urllib", "import socket", "requests"):
        assert token not in source
    assert "import base64" in source
    assert "import hashlib" in source
    assert "import tempfile" in source
    assert "C:\\\\" not in source
    codes = [item.code for item in collect_diagnostics(material_scene())]
    assert "MATERIALS_NOT_RESTORED" not in codes
    assert "MATERIAL_PARTIAL_RECONSTRUCTION" not in codes


def test_payload_is_embedded_once() -> None:
    scene = material_scene()
    second = copy.deepcopy(scene.textures[0])
    second.texture_id = "texture-0001"
    second.color_space = "Non-Color"
    scene.textures.append(second)
    source = PythonScriptGenerator().generate(scene)
    assert source.count("'sha256':") == 1
    assert source.count("'texture_id': 'texture-0001'") == 1


def test_unsupported_node_marks_partial() -> None:
    scene = material_scene()
    scene.materials[0].nodes.append(ShaderNodeData(node_id="node-0003", node_type="ShaderNodeTexNoise", name="Noise", supported=False))
    codes = [item.code for item in collect_diagnostics(scene)]
    assert "MATERIAL_NODE_UNSUPPORTED" in codes
    assert "MATERIAL_PARTIAL_RECONSTRUCTION" in codes
    assert "PARTIAL_SCENE_RECONSTRUCTION" in codes


@pytest.mark.parametrize(
    "mutate, code",
    [
        (lambda s: s.materials.append(copy.deepcopy(s.materials[0])), "DUPLICATE_ID"),
        (lambda s: setattr(s.meshes[0].material_slots[0], "material_id", "material-9999"), "MISSING_MATERIAL_REFERENCE"),
        (lambda s: setattr(s.objects[0].material_slot_bindings[0], "material_id", "material-9999"), "MISSING_MATERIAL_REFERENCE"),
        (lambda s: setattr(s.objects[0].material_slot_bindings[0], "link", "WORLD"), "INVALID_MATERIAL_SLOT_LINK"),
        (lambda s: s.objects[0].material_slot_bindings.pop(), "MATERIAL_SLOT_COUNT_MISMATCH"),
        (lambda s: setattr(s.meshes[0], "material_indices", [0, 1]), "MATERIAL_INDEX_COUNT_MISMATCH"),
        (lambda s: setattr(s.meshes[0], "material_indices", [2]), "INVALID_MATERIAL_INDEX"),
        (lambda s: setattr(s.materials[0].nodes[1], "texture_id", "texture-9999"), "MISSING_TEXTURE_REFERENCE"),
        (lambda s: setattr(s.materials[0].nodes[1], "node_id", "node-0000"), "DUPLICATE_NODE_ID"),
        (lambda s: setattr(s.materials[0].links[0], "to_node_id", "node-9999"), "MISSING_LINK_NODE"),
        (lambda s: setattr(s.materials[0].links[0], "to_socket_identifier", "Nope"), "INVALID_SOCKET_REFERENCE"),
        (lambda s: setattr(s.materials[0], "active_output_node_id", "node-0000"), "INVALID_ACTIVE_OUTPUT"),
        (lambda s: setattr(s.image_payloads[0], "data", "%%%"), "INVALID_IMAGE_BASE64"),
        (lambda s: setattr(s.image_payloads[0], "sha256", "0" * 64), "IMAGE_PAYLOAD_HASH_MISMATCH"),
        (lambda s: setattr(s.image_payloads[0], "size_bytes", 1), "IMAGE_PAYLOAD_SIZE_MISMATCH"),
        (lambda s: setattr(s.textures[0], "payload_id", "payload-9999"), "MISSING_IMAGE_PAYLOAD"),
        (lambda s: setattr(s.textures[0], "width", -1), "INVALID_IMAGE_SIZE"),
        (lambda s: setattr(s.textures[0], "height", 0), "INVALID_IMAGE_SIZE"),
        (lambda s: setattr(s.textures[0], "channels", 9), "INVALID_IMAGE_CHANNELS"),
        (lambda s: setattr(s.materials[0].nodes[0].inputs[1], "default_value", float("nan")), "NON_FINITE_NUMBER"),
        (lambda s: setattr(s.materials[0], "viewport_roughness", float("inf")), "NON_FINITE_NUMBER"),
    ],
)
def test_invalid_material_ir_is_rejected(mutate, code) -> None:
    scene = material_scene()
    mutate(scene)
    assert code in _codes(scene)
    with pytest.raises(GenerationError):
        PythonScriptGenerator().generate(scene)


def test_pixel_payload_size_is_checked() -> None:
    scene = material_scene()
    scene.image_payloads[0] = _payload(b"\x00" * 8, encoding="PIXEL_F32LE")
    assert "IMAGE_PIXEL_SIZE_MISMATCH" in _codes(scene)


def test_missing_texture_is_warning_only() -> None:
    scene = material_scene()
    scene.textures[0].payload_id = None
    scene.textures[0].status = "MISSING"
    scene.textures[0].source_type = "MISSING"
    scene.textures[0].width = 0
    scene.textures[0].height = 0
    result = validate_scene(scene)
    assert result.ok
    assert "TEXTURE_FILE_NOT_FOUND" in {issue.code for issue in result.issues}


def test_socket_fallback_lookup() -> None:
    source = PythonScriptGenerator().generate(material_scene())
    start = source.index("def _find_socket(")
    end = source.index("def _socket_missing(")
    namespace: dict = {}
    exec(source[start:end], namespace)

    class S:
        def __init__(self, identifier, name, kind):
            self.identifier = identifier
            self.name = name
            self.type = kind

    sockets = [S("Value", "Value", "VALUE"), S("Value_001", "Value", "VALUE"), S("", "Other", "RGBA")]
    find = namespace["_find_socket"]
    assert find(sockets, "Value_001", "Value", 1, "VALUE") is sockets[1]
    assert find(sockets, None, "Other", None, "RGBA") is sockets[2]
    assert find(sockets, None, "Value", 1, "VALUE") is sockets[1]
    assert find(sockets, "Missing", "Missing", 5, "VALUE") is None
