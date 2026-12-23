"""Blender オブジェクトから中間データへ変換する抽出処理。"""

from fbx_to_blender_python.extractors.color_attribute import ColorAttributeExtractor
from fbx_to_blender_python.extractors.material import MaterialExtractor
from fbx_to_blender_python.extractors.mesh import MeshExtractor, extract_mesh
from fbx_to_blender_python.extractors.shader_node import ShaderNodeExtractor
from fbx_to_blender_python.extractors.texture import TextureExtractor
from fbx_to_blender_python.extractors.normal import NormalExtractor
from fbx_to_blender_python.extractors.uv import UVExtractor
from fbx_to_blender_python.extractors.object import ExtractContext, ObjectExtractor, extract_object
from fbx_to_blender_python.extractors.scene import SceneExtractor, SceneExtractionError, extract_scene
from fbx_to_blender_python.extractors.transform import TransformExtractor, extract_transform

__all__ = [
    "ColorAttributeExtractor",
    "ExtractContext",
    "NormalExtractor",
    "UVExtractor",
    "MaterialExtractor",
    "ShaderNodeExtractor",
    "TextureExtractor",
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
