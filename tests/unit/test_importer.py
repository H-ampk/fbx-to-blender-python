from pathlib import Path

import pytest

from fbx_to_blender_python.importer import (
    FBXCorruptFileError,
    FBXEmptyFileError,
    FBXFileNotFoundError,
    FBXInvalidExtensionError,
    FBXInvalidOptionsError,
    ImportOptions,
    classify_object_type,
    validate_fbx_path,
)


def _write_binary_fbx_stub(path: Path) -> Path:
    path.write_bytes(b"Kaydara FBX Binary  \x00" + b"\x00" * 16)
    return path


def test_validate_accepts_existing_fbx_path(tmp_path: Path) -> None:
    path = _write_binary_fbx_stub(tmp_path / "model.fbx")
    assert validate_fbx_path(path) == path.resolve()


def test_validate_accepts_japanese_and_space_path(tmp_path: Path) -> None:
    folder = tmp_path / "入力 データ"
    folder.mkdir()
    path = _write_binary_fbx_stub(folder / "モデル 01.fbx")
    assert validate_fbx_path(path).name == "モデル 01.fbx"


def test_validate_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FBXFileNotFoundError) as exc:
        validate_fbx_path(tmp_path / "missing.fbx")
    assert exc.value.code == "FILE_NOT_FOUND"


def test_validate_invalid_extension(tmp_path: Path) -> None:
    path = tmp_path / "model.obj"
    path.write_bytes(b"Kaydara FBX Binary  \x00")
    with pytest.raises(FBXInvalidExtensionError) as exc:
        validate_fbx_path(path)
    assert exc.value.code == "INVALID_EXTENSION"


def test_validate_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.fbx"
    path.write_bytes(b"")
    with pytest.raises(FBXEmptyFileError) as exc:
        validate_fbx_path(path)
    assert exc.value.code == "EMPTY_FILE"


def test_validate_corrupt_header(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.fbx"
    path.write_bytes(b"this is not an fbx")
    with pytest.raises(FBXCorruptFileError) as exc:
        validate_fbx_path(path)
    assert exc.value.code == "CORRUPT_FBX"


def test_default_import_options_preserve_source_data() -> None:
    options = ImportOptions()
    kwargs = options.to_operator_kwargs()
    assert kwargs["global_scale"] == 1.0
    assert kwargs["use_manual_orientation"] is False
    assert kwargs["axis_forward"] == "-Z"
    assert kwargs["axis_up"] == "Y"
    assert kwargs["use_anim"] is True
    assert kwargs["use_custom_normals"] is True
    assert kwargs["use_custom_props"] is True
    assert kwargs["ignore_leaf_bones"] is False


def test_import_options_reject_invalid_scale() -> None:
    with pytest.raises(FBXInvalidOptionsError, match="global_scale"):
        ImportOptions(global_scale=0).validate()


def test_import_options_reject_same_axes() -> None:
    with pytest.raises(FBXInvalidOptionsError, match="axis_forward"):
        ImportOptions(axis_forward="Y", axis_up="-Y").validate()


def test_classify_object_type() -> None:
    assert classify_object_type("MESH") == "MESH"
    assert classify_object_type("ARMATURE") == "ARMATURE"
    assert classify_object_type("CURVE") == "OTHER"
