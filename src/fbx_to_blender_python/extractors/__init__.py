"""Blender オブジェクトから中間データへ変換する抽出処理。"""

from fbx_to_blender_python.extractors.mesh import MeshExtractor, extract_mesh
from fbx_to_blender_python.extractors.object import ExtractContext, ObjectExtractor, extract_object
from fbx_to_blender_python.extractors.scene import SceneExtractor, SceneExtractionError, extract_scene
from fbx_to_blender_python.extractors.transform import TransformExtractor, extract_transform

__all__ = [
    "ExtractContext",
    "MeshExtractor",
    "ObjectExtractor",
    "SceneExtractionError",
    "SceneExtractor",
    "TransformExtractor",
    "extract_mesh",
    "extract_object",
    "extract_scene",
    "extract_transform",
]
