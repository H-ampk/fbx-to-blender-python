"""マテリアル、シェーダーノード、画像ペイロードの IR 検証。"""

from __future__ import annotations

import base64
import binascii
import hashlib
import math
from typing import Any

from fbx_to_blender_python.schema import (
    IMAGE_SOURCE_TYPES,
    IMAGE_STATUSES,
    PAYLOAD_ENCODINGS,
    SUPPORTED_SHADER_NODES,
    MaterialData,
    SceneData,
    ShaderNodeData,
)

MAX_IMAGE_SIZE = 65536
MAX_SLOTS = 32767


def decode_payload(text: str) -> bytes:
    """Base64 を厳密に復号する。"""
    return base64.b64decode(text.encode("ascii"), validate=True)


def _walk_finite(value: Any) -> bool:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return True
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, (list, tuple)):
        return all(_walk_finite(item) for item in value)
    if isinstance(value, dict):
        return all(_walk_finite(item) for item in value.values())
    return False


def _duplicates(ids: list[str]) -> set[str]:
    seen: set[str] = set()
    dup: set[str] = set()
    for item in ids:
        if item in seen:
            dup.add(item)
        seen.add(item)
    return dup


def validate_materials(result: Any, scene: SceneData) -> None:
    materials_by_id = {material.material_id: material for material in scene.materials}
    textures_by_id = {texture.texture_id: texture for texture in scene.textures}
    payloads = _validate_payloads(result, scene)
    _validate_slots(result, scene, materials_by_id)
    for material in scene.materials:
        _validate_material(result, material, textures_by_id)
    for texture in scene.textures:
        _validate_texture(result, texture, payloads)


def _validate_payloads(result: Any, scene: SceneData) -> dict[str, Any]:
    payloads: dict[str, Any] = {}
    for payload_id in sorted(_duplicates([item.payload_id for item in scene.image_payloads])):
        result.add("ERROR", "DUPLICATE_ID", f"画像ペイロード ID {payload_id} が重複しています。", payload_id=payload_id)
    for payload in scene.image_payloads:
        payloads[payload.payload_id] = payload
        if payload.encoding not in PAYLOAD_ENCODINGS:
            result.add(
                "ERROR",
                "INVALID_IMAGE_PAYLOAD_ENCODING",
                f"画像ペイロード {payload.payload_id} の符号化 {payload.encoding} は不正です。",
                payload_id=payload.payload_id,
            )
        try:
            raw = decode_payload(payload.data)
        except (binascii.Error, ValueError, UnicodeEncodeError):
            result.add(
                "ERROR",
                "INVALID_IMAGE_BASE64",
                f"画像ペイロード {payload.payload_id} の Base64 データが不正です。",
                payload_id=payload.payload_id,
            )
            continue
        if len(raw) != payload.size_bytes:
            result.add(
                "ERROR",
                "IMAGE_PAYLOAD_SIZE_MISMATCH",
                f"画像ペイロード {payload.payload_id} のサイズが一致しません。",
                payload_id=payload.payload_id,
            )
        digest = hashlib.sha256(raw).hexdigest()
        if digest != str(payload.sha256).lower():
            result.add(
                "ERROR",
                "IMAGE_PAYLOAD_HASH_MISMATCH",
                f"画像ペイロード {payload.payload_id} の SHA-256 が一致しません。",
                payload_id=payload.payload_id,
            )
    return payloads


def _check_slot(result: Any, slot: Any, index: int, materials_by_id: dict, owner: str, **context: Any) -> None:
    if slot.link not in {"DATA", "OBJECT"}:
        result.add(
            "ERROR",
            "INVALID_MATERIAL_SLOT_LINK",
            f"{owner} のスロット {index} のリンク {slot.link} は不正です。",
            slot_index=index,
            **context,
        )
    if slot.material_id is not None and slot.material_id not in materials_by_id:
        result.add(
            "ERROR",
            "MISSING_MATERIAL_REFERENCE",
            f"{owner} のスロット {index} が存在しないマテリアル {slot.material_id} を参照しています。",
            slot_index=index,
            material_id=slot.material_id,
            **context,
        )


def _validate_slots(result: Any, scene: SceneData, materials_by_id: dict) -> None:
    meshes_by_id = {mesh.mesh_id: mesh for mesh in scene.meshes}
    for mesh in scene.meshes:
        if mesh.material_slots is None:
            continue
        if len(mesh.material_slots) > MAX_SLOTS:
            result.add(
                "ERROR",
                "INVALID_MATERIAL_SLOT_COUNT",
                f"メッシュ {mesh.mesh_id} のマテリアルスロット数が上限を超えています。",
                mesh_id=mesh.mesh_id,
            )
        for index, slot in enumerate(mesh.material_slots):
            _check_slot(result, slot, index, materials_by_id, f"メッシュ {mesh.mesh_id}", mesh_id=mesh.mesh_id)
            if slot.link != "DATA":
                result.add(
                    "ERROR",
                    "INVALID_MATERIAL_SLOT_LINK",
                    f"メッシュ {mesh.mesh_id} のスロット {index} は DATA である必要があります。",
                    mesh_id=mesh.mesh_id,
                    slot_index=index,
                )
        if mesh.faces and len(mesh.material_indices) != len(mesh.faces):
            result.add(
                "ERROR",
                "MATERIAL_INDEX_COUNT_MISMATCH",
                f"メッシュ {mesh.mesh_id} のマテリアルインデックス数と面数が一致しません。",
                mesh_id=mesh.mesh_id,
            )
        slot_count = len(mesh.material_slots)
        for face_index, material_index in enumerate(mesh.material_indices):
            if material_index >= max(slot_count, 1):
                result.add(
                    "ERROR",
                    "INVALID_MATERIAL_INDEX",
                    f"メッシュ {mesh.mesh_id} の面 {face_index} のマテリアルインデックスがスロット数を超えています。",
                    mesh_id=mesh.mesh_id,
                    face_index=face_index,
                    material_index=material_index,
                )
                break
    for obj in scene.objects:
        if obj.material_slot_bindings is None:
            continue
        for index, slot in enumerate(obj.material_slot_bindings):
            _check_slot(result, slot, index, materials_by_id, f"オブジェクト {obj.name}", object_id=obj.object_id)
        mesh = meshes_by_id.get(obj.data_id) if obj.data_id is not None else None
        if mesh is not None and mesh.material_slots is not None and len(mesh.material_slots) != len(obj.material_slot_bindings):
            result.add(
                "ERROR",
                "MATERIAL_SLOT_COUNT_MISMATCH",
                f"オブジェクト {obj.name} のスロット数がメッシュ {mesh.mesh_id} と一致しません。",
                object_id=obj.object_id,
                mesh_id=mesh.mesh_id,
            )


def _validate_material(result: Any, material: MaterialData, textures_by_id: dict) -> None:
    context = {"material_id": material.material_id}
    values = [
        list(material.base_color),
        material.metallic,
        material.roughness,
        material.alpha,
        list(material.emission),
        list(material.viewport_color) if material.viewport_color is not None else [],
        material.viewport_metallic,
        material.viewport_roughness,
        material.render_settings or {},
    ]
    if not _walk_finite(values):
        result.add("ERROR", "NON_FINITE_NUMBER", f"マテリアル {material.name} に非有限値があります。", **context)
    if material.nodes is None:
        if material.node_tree is not None:
            result.add(
                "WARNING",
                "LEGACY_MATERIAL_NODE_TREE",
                f"マテリアル {material.name} の旧形式 node_tree は復元しません。",
                **context,
            )
        return

    node_ids = [node.node_id for node in material.nodes]
    for node_id in sorted(_duplicates(node_ids)):
        result.add("ERROR", "DUPLICATE_NODE_ID", f"マテリアル {material.name} のノード ID {node_id} が重複しています。", node_id=node_id, **context)
    nodes = {node.node_id: node for node in material.nodes}
    for node in material.nodes:
        _validate_node(result, material, node, nodes, textures_by_id)
    if material.active_output_node_id is not None:
        active = nodes.get(material.active_output_node_id)
        if active is None or active.node_type != "ShaderNodeOutputMaterial":
            result.add(
                "ERROR",
                "INVALID_ACTIVE_OUTPUT",
                f"マテリアル {material.name} のアクティブ出力 {material.active_output_node_id} は Material Output ではありません。",
                **context,
            )
    for index, link in enumerate(material.links or []):
        link_context = {**context, "link_index": index}
        source = nodes.get(link.from_node_id)
        target = nodes.get(link.to_node_id)
        if source is None or target is None:
            result.add(
                "ERROR",
                "MISSING_LINK_NODE",
                f"マテリアル {material.name} の接続 {index} が存在しないノードを参照しています。",
                **link_context,
            )
            continue
        _check_link_socket(result, material, source, source.outputs, link.from_socket_identifier, link.from_socket_name, link.from_socket_index, link_context)
        _check_link_socket(result, material, target, target.inputs, link.to_socket_identifier, link.to_socket_name, link.to_socket_index, link_context)
        if not source.supported or not target.supported:
            result.add(
                "WARNING",
                "MATERIAL_LINK_NOT_RESTORED",
                f"マテリアル {material.name} の接続 {index} は未対応ノードを含むため復元しません。",
                **link_context,
            )


def _validate_node(result: Any, material: MaterialData, node: ShaderNodeData, nodes: dict, textures_by_id: dict) -> None:
    context = {"material_id": material.material_id, "node_id": node.node_id}
    if not _walk_finite([list(node.location), node.width, node.properties]):
        result.add("ERROR", "NON_FINITE_NUMBER", f"ノード {node.name} に非有限値があります。", **context)
    if node.supported and node.node_type not in SUPPORTED_SHADER_NODES:
        result.add(
            "WARNING",
            "MATERIAL_NODE_UNSUPPORTED",
            f"マテリアル {material.name} のノード {node.name} ({node.node_type}) は復元対象外です。",
            **context,
        )
    if not node.supported:
        result.add(
            "WARNING",
            "MATERIAL_NODE_UNSUPPORTED",
            f"マテリアル {material.name} のノード {node.name} ({node.node_type}) は未対応です。",
            **context,
        )
    if node.texture_id is not None and node.texture_id not in textures_by_id:
        result.add(
            "ERROR",
            "MISSING_TEXTURE_REFERENCE",
            f"ノード {node.name} が存在しない画像 {node.texture_id} を参照しています。",
            texture_id=node.texture_id,
            **context,
        )
    if node.parent_node_id is not None and node.parent_node_id not in nodes:
        result.add("ERROR", "MISSING_PARENT_NODE", f"ノード {node.name} の親ノードが存在しません。", **context)
    for direction, sockets in (("inputs", node.inputs), ("outputs", node.outputs)):
        identifiers = [socket.identifier for socket in sockets if socket.identifier]
        for identifier in sorted(_duplicates(identifiers)):
            result.add(
                "ERROR",
                "DUPLICATE_SOCKET_IDENTIFIER",
                f"ノード {node.name} の {direction} ソケット識別子 {identifier} が重複しています。",
                **context,
            )
        for position, socket in enumerate(sockets):
            if socket.index != position:
                result.add(
                    "ERROR",
                    "INVALID_SOCKET_INDEX",
                    f"ノード {node.name} の {direction} ソケット番号 {socket.index} が不正です。",
                    **context,
                )
            if not _walk_finite(socket.default_value):
                result.add("ERROR", "NON_FINITE_NUMBER", f"ノード {node.name} のソケット {socket.name} に非有限値があります。", **context)


def _check_link_socket(result, material, node, sockets, identifier, name, index, context) -> None:
    if identifier:
        if any(socket.identifier == identifier for socket in sockets):
            return
        result.add(
            "ERROR",
            "INVALID_SOCKET_REFERENCE",
            f"マテリアル {material.name} の接続がノード {node.name} に存在しないソケット {identifier} を参照しています。",
            **context,
        )
        return
    if index is not None:
        if 0 <= index < len(sockets):
            return
        result.add(
            "ERROR",
            "INVALID_SOCKET_REFERENCE",
            f"マテリアル {material.name} の接続がノード {node.name} の範囲外ソケット {index} を参照しています。",
            **context,
        )
        return
    if name and any(socket.name == name for socket in sockets):
        return
    result.add(
        "ERROR",
        "INVALID_SOCKET_REFERENCE",
        f"マテリアル {material.name} の接続がノード {node.name} のソケットを特定できません。",
        **context,
    )


def _validate_texture(result: Any, texture: Any, payloads: dict) -> None:
    context = {"texture_id": texture.texture_id}
    if texture.source_type not in IMAGE_SOURCE_TYPES:
        result.add("WARNING", "TEXTURE_SOURCE_UNSUPPORTED", f"画像 {texture.name} のソース {texture.source_type} は未対応です。", **context)
    if texture.status is not None and texture.status not in IMAGE_STATUSES:
        result.add("ERROR", "INVALID_TEXTURE_STATUS", f"画像 {texture.name} の状態 {texture.status} は不正です。", **context)
    for label, value in (("width", texture.width), ("height", texture.height)):
        if value is None:
            continue
        if value < 0 or value > MAX_IMAGE_SIZE:
            result.add("ERROR", "INVALID_IMAGE_SIZE", f"画像 {texture.name} の {label}={value} は不正です。", **context)
    if texture.channels is not None and not (1 <= texture.channels <= 4):
        result.add("ERROR", "INVALID_IMAGE_CHANNELS", f"画像 {texture.name} のチャンネル数 {texture.channels} は不正です。", **context)
    if texture.bit_depth is not None and not (1 <= texture.bit_depth <= 32):
        result.add("ERROR", "INVALID_IMAGE_BIT_DEPTH", f"画像 {texture.name} のビット深度 {texture.bit_depth} は不正です。", **context)
    if texture.generated is not None and not _walk_finite(texture.generated):
        result.add("ERROR", "NON_FINITE_NUMBER", f"画像 {texture.name} の生成設定に非有限値があります。", **context)

    if texture.payload_id is not None:
        payload = payloads.get(texture.payload_id)
        if payload is None:
            result.add(
                "ERROR",
                "MISSING_IMAGE_PAYLOAD",
                f"画像 {texture.name} が存在しないペイロード {texture.payload_id} を参照しています。",
                payload_id=texture.payload_id,
                **context,
            )
            return
        if not texture.width or not texture.height:
            result.add("ERROR", "INVALID_IMAGE_SIZE", f"画像 {texture.name} のサイズが 0 です。", **context)
        elif payload.encoding == "PIXEL_F32LE" and payload.size_bytes != texture.width * texture.height * 16:
            result.add(
                "ERROR",
                "IMAGE_PIXEL_SIZE_MISMATCH",
                f"画像 {texture.name} のピクセルデータサイズが画像サイズと一致しません。",
                **context,
            )
    elif texture.embedded_data is not None:
        try:
            decode_payload(texture.embedded_data)
        except (binascii.Error, ValueError, UnicodeEncodeError):
            result.add("ERROR", "INVALID_IMAGE_BASE64", f"画像 {texture.name} の Base64 データが不正です。", **context)
    elif texture.status == "AVAILABLE":
        result.add("ERROR", "MISSING_IMAGE_PAYLOAD", f"画像 {texture.name} は利用可能とされていますがデータがありません。", **context)

    if texture.status == "MISSING":
        result.add("WARNING", "TEXTURE_FILE_NOT_FOUND", f"画像 {texture.name} は欠損しています。", **context)
    elif texture.status == "UNSUPPORTED":
        result.add("WARNING", "TEXTURE_SOURCE_UNSUPPORTED", f"画像 {texture.name} のソースは未対応です。", **context)
    elif texture.status == "FAILED":
        result.add("WARNING", "TEXTURE_EMBED_FAILED", f"画像 {texture.name} のデータを抽出できませんでした。", **context)
