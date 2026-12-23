"""統合テスト用の最小 Blender スクリプト。"""

from __future__ import annotations

import sys

import bpy


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def main() -> int:
    args = blender_args()
    print("BPY", bpy.app.version_string)
    if "--echo" in args:
        index = args.index("--echo")
        value = args[index + 1] if index + 1 < len(args) else ""
        print("ARGS", value)
    print("stderr-probe", file=sys.stderr)
    if "--fail" in args:
        print("intentional failure", file=sys.stderr)
        return 7
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
