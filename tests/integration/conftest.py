import pytest

from fbx_to_blender_python.blender_cli import BlenderNotFoundError, resolve_blender_executable


@pytest.fixture(scope="session")
def blender_executable():
    try:
        return resolve_blender_executable()
    except BlenderNotFoundError as exc:
        pytest.skip(f"Blender が見つからないため統合テストをスキップします: {exc}")
