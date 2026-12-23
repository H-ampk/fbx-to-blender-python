"""生成コードを通常の Python で実行するための最小限の bpy 代替。

Blender の挙動を完全には再現しない。生成コードの構造とデータ保持を確認する。
"""

from __future__ import annotations

import math
import types


class FakeMatrix:
    """mathutils.Matrix の最小限の代替。行優先の 4x4 行列。"""

    def __init__(self, rows=None) -> None:
        if rows is None:
            rows = [[1.0 if r == c else 0.0 for c in range(4)] for r in range(4)]
        self._rows = [[float(value) for value in row] for row in rows]

    def __getitem__(self, index: int) -> list[float]:
        return self._rows[index]

    def __iter__(self):
        return iter(self._rows)

    def __matmul__(self, other: "FakeMatrix") -> "FakeMatrix":
        return FakeMatrix(
            [
                [sum(self._rows[r][k] * other._rows[k][c] for k in range(4)) for c in range(4)]
                for r in range(4)
            ]
        )

    def __eq__(self, other) -> bool:
        return isinstance(other, FakeMatrix) and self._rows == other._rows

    def copy(self) -> "FakeMatrix":
        return FakeMatrix(self._rows)

    def to_list(self) -> list[list[float]]:
        return [list(row) for row in self._rows]


def _axis_rotation(axis: str, angle: float) -> FakeMatrix:
    c, s = math.cos(angle), math.sin(angle)
    if axis == "X":
        return FakeMatrix([[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1]])
    if axis == "Y":
        return FakeMatrix([[c, 0, s, 0], [0, 1, 0, 0], [-s, 0, c, 0], [0, 0, 0, 1]])
    return FakeMatrix([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])


def _quaternion_matrix(w: float, x: float, y: float, z: float) -> FakeMatrix:
    norm = math.sqrt(w * w + x * x + y * y + z * z)
    if norm == 0.0:
        return FakeMatrix()
    w, x, y, z = w / norm, x / norm, y / norm, z / norm
    return FakeMatrix(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 0],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 0],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), 0],
            [0, 0, 0, 1],
        ]
    )


def _rotation_matrix(obj: "FakeObject") -> FakeMatrix:
    mode = obj.rotation_mode
    if mode == "QUATERNION":
        return _quaternion_matrix(*obj.rotation_quaternion)
    if mode == "AXIS_ANGLE":
        angle, x, y, z = obj.rotation_axis_angle
        norm = math.sqrt(x * x + y * y + z * z)
        if norm == 0.0:
            return FakeMatrix()
        half = angle / 2.0
        s = math.sin(half) / norm
        return _quaternion_matrix(math.cos(half), x * s, y * s, z * s)
    angles = dict(zip("XYZ", obj.rotation_euler))
    result = FakeMatrix()
    # Blender の XYZ は X、Y、Z の順に回転を適用する。
    for axis in mode:
        result = _axis_rotation(axis, angles[axis]) @ result
    return result


def _basis(obj: "FakeObject") -> FakeMatrix:
    x, y, z = obj.location
    translation = FakeMatrix([[1, 0, 0, x], [0, 1, 0, y], [0, 0, 1, z], [0, 0, 0, 1]])
    sx, sy, sz = obj.scale
    scale = FakeMatrix([[sx, 0, 0, 0], [0, sy, 0, 0], [0, 0, sz, 0], [0, 0, 0, 1]])
    return translation @ _rotation_matrix(obj) @ scale


def make_fake_mathutils() -> types.ModuleType:
    module = types.ModuleType("mathutils")
    module.Matrix = FakeMatrix
    return module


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
    def __init__(self, vertices, loop_start: int = 0) -> None:
        self.vertices = tuple(vertices)
        self.use_smooth = False
        self.loop_start = loop_start
        self.loop_total = len(self.vertices)


class FakeEdge(tuple):
    """辺。既存テストとの互換のためタプルとしても振る舞う。"""

    def __new__(cls, vertices):
        edge = super().__new__(cls, tuple(vertices))
        edge.vertices = tuple(vertices)
        edge.use_seam = False
        edge.use_edge_sharp = False
        return edge


class _Items(list):
    """foreach_set / foreach_get を持つ要素列。"""

    def __init__(self, items, prop: str, width: int) -> None:
        super().__init__(items)
        self._prop = prop
        self._width = width

    def foreach_set(self, prop, values) -> None:
        assert prop == self._prop
        width = self._width
        values = list(values)
        assert len(values) == len(self) * width
        for index, item in enumerate(self):
            setattr(item, prop, tuple(values[index * width : (index + 1) * width]))

    def foreach_get(self, prop, values) -> None:
        assert prop == self._prop
        width = self._width
        for index, item in enumerate(self):
            for offset, value in enumerate(getattr(item, prop)):
                values[index * width + offset] = value


class _LayerStore(list):
    def __init__(self) -> None:
        super().__init__()
        self.active_index = -1
        self.active_render_index = -1

    def _created(self, item) -> None:
        self.append(item)
        if self.active_index < 0:
            self.active_index = 0
            self.active_render_index = 0


class FakeUVLayers(_LayerStore):
    def __init__(self, mesh: "FakeMesh") -> None:
        super().__init__()
        self._mesh = mesh

    def new(self, name: str):
        if len(self) >= 8:
            return None
        names = [item.name for item in self] + [item.name for item in self._mesh.color_attributes]
        actual = name
        suffix = 1
        while actual in names:
            actual = f"{name}.{suffix:03d}"
            suffix += 1
        layer = types.SimpleNamespace(
            name=actual,
            data=_Items([types.SimpleNamespace(uv=(0.0, 0.0), pin_uv=False) for _ in self._mesh.loops], "uv", 2),
        )
        self._created(layer)
        return layer


class FakeColorAttributes(list):
    def __init__(self, mesh: "FakeMesh") -> None:
        super().__init__()
        self._mesh = mesh
        self.active_color_index = -1
        self.render_color_index = -1

    def new(self, name: str, type: str, domain: str):
        names = [item.name for item in self] + [item.name for item in self._mesh.uv_layers]
        actual = name
        suffix = 1
        while actual in names:
            actual = f"{name}.{suffix:03d}"
            suffix += 1
        count = len(self._mesh.vertices) if domain == "POINT" else len(self._mesh.loops)
        attribute = types.SimpleNamespace(
            name=actual,
            data_type=type,
            domain=domain,
            data=_Items([types.SimpleNamespace(color=(1.0, 1.0, 1.0, 1.0)) for _ in range(count)], "color", 4),
        )
        self.append(attribute)
        if self.active_color_index < 0:
            self.active_color_index = 0
            self.render_color_index = 0
        return attribute


class FakeAttributes(list):
    def __init__(self, mesh: "FakeMesh") -> None:
        super().__init__()
        self._mesh = mesh

    def get(self, name: str):
        for item in self:
            if item.name == name:
                return item
        return None

    def new(self, name: str, type: str, domain: str):
        attribute = types.SimpleNamespace(
            name=name,
            data_type=type,
            domain=domain,
            data=_Items([types.SimpleNamespace(value=(0, 0)) for _ in self._mesh.loops], "value", 2),
        )
        self.append(attribute)
        if name == "custom_normal":
            self._mesh.has_custom_normals = True
        return attribute


class FakeMesh(_Named):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.vertices: list = []
        self.edges: list = []
        self.polygons: list[FakePolygon] = []
        self.loops: list = []
        self.use_fake_user = False
        self.updated = False
        self.has_custom_normals = False
        self.custom_normals: list = []
        self.uv_layers = FakeUVLayers(self)
        self.color_attributes = FakeColorAttributes(self)
        self.attributes = FakeAttributes(self)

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
        self.edges = [FakeEdge(edge) for edge in edge_list]
        self.polygons = []
        self.loops = []
        for face in faces:
            self.polygons.append(FakePolygon(face, len(self.loops)))
            self.loops.extend(types.SimpleNamespace(vertex_index=index) for index in face)

    def update(self) -> None:
        self.updated = True

    def normals_split_custom_set(self, normals) -> None:
        self.custom_normals = [tuple(normal) for normal in normals]
        self.has_custom_normals = True


class FakeObject(_Named):
    def __init__(self, name: str, data) -> None:
        super().__init__(name)
        self.data = data
        self.type = "MESH" if isinstance(data, FakeMesh) else "EMPTY"
        self.location = (0.0, 0.0, 0.0)
        self.rotation_mode = "XYZ"
        self.rotation_euler = (0.0, 0.0, 0.0)
        self.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        self.rotation_axis_angle = (0.0, 0.0, 1.0, 0.0)
        self.scale = (1.0, 1.0, 1.0)
        self._parent = None
        self.parent_type = "OBJECT"
        self._matrix_parent_inverse = FakeMatrix()
        self.empty_display_type = "PLAIN_AXES"
        self.empty_display_size = 1.0

    @property
    def parent(self):
        return self._parent

    @parent.setter
    def parent(self, value) -> None:
        # Blender と同じく、parent の代入で matrix_parent_inverse を単位行列へ戻す。
        self._parent = value
        self._matrix_parent_inverse = FakeMatrix()

    @property
    def matrix_parent_inverse(self) -> FakeMatrix:
        return self._matrix_parent_inverse.copy()

    @matrix_parent_inverse.setter
    def matrix_parent_inverse(self, value) -> None:
        self._matrix_parent_inverse = FakeMatrix(value)

    @property
    def matrix_basis(self) -> FakeMatrix:
        return _basis(self)

    @property
    def matrix_local(self) -> FakeMatrix:
        if self._parent is None:
            return _basis(self)
        return self._matrix_parent_inverse @ _basis(self)

    @property
    def matrix_world(self) -> FakeMatrix:
        if self._parent is None:
            return _basis(self)
        return self._parent.matrix_world @ self._matrix_parent_inverse @ _basis(self)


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
    updates = {"count": 0}

    def update() -> None:
        updates["count"] += 1

    view_layer = types.SimpleNamespace(update=update, updates=updates)
    module.context = types.SimpleNamespace(scene=scene, collection=root, view_layer=view_layer)
    return module


def run_generated(source: str, bpy: types.ModuleType | None = None) -> tuple[dict, types.ModuleType]:
    """生成コードを __main__ として実行し、名前空間と fake bpy を返す。"""
    import sys

    fake = bpy or make_fake_bpy()
    previous = sys.modules.get("bpy")
    previous_mathutils = sys.modules.get("mathutils")
    sys.modules["bpy"] = fake
    sys.modules["mathutils"] = make_fake_mathutils()
    try:
        namespace: dict = {"__name__": "__main__"}
        exec(compile(source, "<generated>", "exec"), namespace)
    finally:
        if previous is None:
            sys.modules.pop("bpy", None)
        else:
            sys.modules["bpy"] = previous
        if previous_mathutils is None:
            sys.modules.pop("mathutils", None)
        else:
            sys.modules["mathutils"] = previous_mathutils
    return namespace, fake
