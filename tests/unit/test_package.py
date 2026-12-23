from fbx_to_blender_python import __version__
from fbx_to_blender_python.schema import SceneData


def test_package_version() -> None:
    assert __version__ == "0.0.1"


def test_scene_data_starts_empty() -> None:
    scene = SceneData()
    assert scene.objects == []
