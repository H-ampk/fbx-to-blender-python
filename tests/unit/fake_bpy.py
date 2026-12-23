"""生成コードを通常の Python で実行するための最小限の bpy 代替。

Blender の挙動を完全には再現しない。生成コードの構造とデータ保持を確認する。
"""

from __future__ import annotations

import types


class _Props(dict):
    pass


class _Named:
    def __init__(self, name: str) -> None:
        self.name = name
        self._props: dict = {}

    def __setitem__(self, key, value) -> None:
        self._props[key] = value

    def __getitem__(self, key):
        return self._props[key]

    def get(self, key, default=None):
        return self._props.get(key, default)


def _unique(existing: list, name: str) -> str:
    names = {item.name for item in existing}
    if name not in names:
        return name
    index = 1
    while f"{name}.{index:03d}" in names:
        index += 1
    return f"{name}.{index:03d}"


class FakePolygon:
    def __init__(self, vertices) -> None:
        self.vertices = tuple(vertices)
        self.use_smooth = False


class FakeMesh(_Named):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.vertices: list = []
        self.edges: list = []
        self.polygons: list[FakePolygon] = []
        self.use_fake_user = False
        self.updated = False

    def from_pydata(self, vertices, edges, faces) -> None:
        self.vertices = [tuple(vertex) for vertex in vertices]
        edge_list = [tuple(edge) for edge in edges]
        seen = {frozenset(edge) for edge in edge_list}
        for face in faces:
            for position in range(len(face)):
                edge = (face[position], face[(position + 1) % len(face)])
                if frozenset(edge) not in seen:
                    seen.add(frozenset(edge))
                    edge_list.append(edge)
        self.edges = edge_list
        self.polygons = [FakePolygon(face) for face in faces]

    def update(self) -> None:
        self.updated = True


class FakeObject(_Named):
    def __init__(self, name: str, data) -> None:
        super().__init__(name)
        self.data = data
        self.type = "MESH" if isinstance(data, FakeMesh) else "EMPTY"
        self.location = (0.0, 0.0, 0.0)
        self.parent = None


class _LinkList(list):
    def link(self, item) -> None:
        self.append(item)


class FakeCollection(_Named):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.objects = _LinkList()
        self.children = _LinkList()


class _Store(list):
    def __init__(self, factory) -> None:
        super().__init__()
        self._factory = factory

    def new(self, name: str, *args):
        item = self._factory(_unique(self, name), *args)
        self.append(item)
        return item


def make_fake_bpy() -> types.ModuleType:
    module = types.ModuleType("bpy")
    data = types.SimpleNamespace(
        meshes=_Store(FakeMesh),
        objects=_Store(FakeObject),
        collections=_Store(FakeCollection),
        materials=_Store(_Named),
    )
    root = FakeCollection("Scene Collection")
    scene = types.SimpleNamespace(collection=root)
    module.data = data
    module.context = types.SimpleNamespace(scene=scene, collection=root)
    return module


def run_generated(source: str, bpy: types.ModuleType | None = None) -> tuple[dict, types.ModuleType]:
    """生成コードを __main__ として実行し、名前空間と fake bpy を返す。"""
    import sys

    fake = bpy or make_fake_bpy()
    previous = sys.modules.get("bpy")
    sys.modules["bpy"] = fake
    try:
        namespace: dict = {"__name__": "__main__"}
        exec(compile(source, "<generated>", "exec"), namespace)
    finally:
        if previous is None:
            sys.modules.pop("bpy", None)
        else:
            sys.modules["bpy"] = previous
    return namespace, fake
