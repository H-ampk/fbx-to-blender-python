"""通常の Python から Blender CLI を起動するための補助処理。

Blender の実行ファイルパスはソースコードに固定しない。
優先順位は CLI 引数、環境変数 BLENDER_EXECUTABLE、PATH 上の実行ファイル。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path


class BlenderNotFoundError(FileNotFoundError):
    """Blender 実行ファイルを解決できないときに送出する。"""


def _existing_file(path: str | os.PathLike[str] | None) -> Path | None:
    if not path:
        return None
    candidate = Path(path).expanduser()
    if candidate.is_file():
        return candidate.resolve()
    return None


def resolve_blender_executable(
    cli_path: str | os.PathLike[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] | None = None,
) -> Path:
    """Blender 実行ファイルを CLI、環境変数、PATH の順で解決する。"""
    environ = os.environ if env is None else env
    finder = shutil.which if which is None else which

    if cli_path:
        resolved = _existing_file(cli_path)
        if resolved is None:
            raise BlenderNotFoundError(f"指定された Blender 実行ファイルが見つかりません: {cli_path}")
        return resolved

    env_path = environ.get("BLENDER_EXECUTABLE")
    if env_path:
        resolved = _existing_file(env_path)
        if resolved is None:
            raise BlenderNotFoundError(
                f"環境変数 BLENDER_EXECUTABLE のパスが見つかりません: {env_path}"
            )
        return resolved

    for name in ("blender", "blender.exe"):
        found = finder(name)
        resolved = _existing_file(found)
        if resolved is not None:
            return resolved

    raise BlenderNotFoundError(
        "Blender 実行ファイルが見つかりません。"
        " CLI 引数、環境変数 BLENDER_EXECUTABLE、または PATH を設定してください。"
    )


def run_blender(
    blender_args: Sequence[str],
    *,
    executable: str | os.PathLike[str] | None = None,
    timeout: float | None = 120,
    env: Mapping[str, str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """解決した Blender 実行ファイルでコマンドを実行する。"""
    blender = resolve_blender_executable(executable, env=env)
    command = [str(blender), *blender_args]
    run_env = None
    if env is not None:
        run_env = os.environ.copy()
        run_env.update(env)
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        env=run_env,
        cwd=str(cwd) if cwd is not None else None,
    )


def run_blender_python(
    script: str | os.PathLike[str],
    script_args: Sequence[str] | None = None,
    *,
    executable: str | os.PathLike[str] | None = None,
    factory_startup: bool = True,
    timeout: float | None = 120,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """バックグラウンドで Blender Python スクリプトを実行する。"""
    args = ["--background"]
    if factory_startup:
        args.append("--factory-startup")
    args.extend(["--python", str(Path(script))])
    if script_args:
        args.append("--")
        args.extend(script_args)
    return run_blender(args, executable=executable, timeout=timeout, env=env)
