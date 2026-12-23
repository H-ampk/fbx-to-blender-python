from pathlib import Path

import pytest

from fbx_to_blender_python.blender_cli import BlenderNotFoundError, resolve_blender_executable


def test_cli_path_has_priority(tmp_path: Path) -> None:
    cli_blender = tmp_path / "cli-blender.exe"
    env_blender = tmp_path / "env-blender.exe"
    path_blender = tmp_path / "path-blender.exe"
    for item in (cli_blender, env_blender, path_blender):
        item.write_text("", encoding="utf-8")

    resolved = resolve_blender_executable(
        cli_blender,
        env={"BLENDER_EXECUTABLE": str(env_blender)},
        which=lambda _name: str(path_blender),
    )
    assert resolved == cli_blender.resolve()


def test_env_var_is_used_when_cli_is_missing(tmp_path: Path) -> None:
    env_blender = tmp_path / "env-blender.exe"
    path_blender = tmp_path / "path-blender.exe"
    env_blender.write_text("", encoding="utf-8")
    path_blender.write_text("", encoding="utf-8")

    resolved = resolve_blender_executable(
        env={"BLENDER_EXECUTABLE": str(env_blender)},
        which=lambda _name: str(path_blender),
    )
    assert resolved == env_blender.resolve()


def test_path_lookup_is_used_last(tmp_path: Path) -> None:
    path_blender = tmp_path / "blender.exe"
    path_blender.write_text("", encoding="utf-8")

    resolved = resolve_blender_executable(
        env={},
        which=lambda name: str(path_blender) if name in {"blender", "blender.exe"} else None,
    )
    assert resolved == path_blender.resolve()


def test_missing_cli_path_raises(tmp_path: Path) -> None:
    missing = tmp_path / "missing-blender.exe"
    with pytest.raises(BlenderNotFoundError, match="指定された Blender"):
        resolve_blender_executable(missing, env={}, which=lambda _name: None)


def test_missing_env_path_raises(tmp_path: Path) -> None:
    missing = tmp_path / "missing-env-blender.exe"
    with pytest.raises(BlenderNotFoundError, match="BLENDER_EXECUTABLE"):
        resolve_blender_executable(env={"BLENDER_EXECUTABLE": str(missing)}, which=lambda _name: None)


def test_unresolved_blender_raises() -> None:
    with pytest.raises(BlenderNotFoundError, match="見つかりません"):
        resolve_blender_executable(env={}, which=lambda _name: None)


def test_source_does_not_hardcode_local_steam_path() -> None:
    source = Path(__file__).resolve().parents[2] / "src" / "fbx_to_blender_python" / "blender_cli.py"
    text = source.read_text(encoding="utf-8")
    assert "Steam" not in text
    assert "Program Files" not in text
