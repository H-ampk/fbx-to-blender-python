"""抽出単体テスト用の偽 Blender オブジェクト。実モデルは使わない。"""

from __future__ import annotations

from types import SimpleNamespace


class FakeMatrix:
    def __init__(self, rows: list[list[float]]) -> None:
        self._rows = rows

    def __getitem__(self, index: int) -> list[float]:
        return self._rows[index]


IDENTITY = FakeMatrix(
    [
        [1.0, 0.0, 0.0, 0.0],
        [0.0, 1.0, 0.0, 0.0],
        [0.0, 0.0, 1.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]
)


def translation_matrix(x: float, y: float, z: float) -> FakeMatrix:
    return FakeMatrix(
        [
            [1.0, 0.0, 0.0, x],
            [0.0, 1.0, 0.0, y],
            [0.0, 0.0, 1.0, z],
            [0.0, 0.0, 0.0, 1.0],
        ]
    )


class FakeUVLayers(list):
    def __init__(self, layers) -> None:
        super().__init__(layers)
        self.active_index = 0 if layers else -1
        self.active_render_index = 0 if layers else -1


class FakeColorAttributes(list):
    def __init__(self) -> None:
        super().__init__()
        self.active_color_index = -1
        self.render_color_index = -1


class FakeAttributes(list):
    def get(self, name: str):
        for item in self:
            if getattr(item, "name", None) == name:
                return item
        return None


class FakeMesh:
    def __init__(
        self,
        name: str,
        vertices: list[tuple[float, float, float]],
        edges: list[tuple[int, int]],
        faces: list[list[int]],
        *,
        smooth: list[bool] | None = None,
        uv_layers: list[str] | None = None,
        pointer: int | None = None,
    ) -> None:
        self.name = name
        self.vertices = [SimpleNamespace(co=coords) for coords in vertices]
        self.edges = [SimpleNamespace(vertices=edge, use_seam=False, use_edge_sharp=False) for edge in edges]
        flags = smooth if smooth is not None else [False] * len(faces)
        self.polygons = []
        self.loops = []
        for index, face in enumerate(faces):
            self.polygons.append(
                SimpleNamespace(
                    vertices=face,
                    use_smooth=flags[index],
                    loop_start=len(self.loops),
                    loop_total=len(face),
                )
            )
            self.loops.extend(SimpleNamespace(vertex_index=vertex, normal=(0.0, 0.0, 1.0)) for vertex in face)
        self.corner_normals = [SimpleNamespace(vector=(0.0, 0.0, 1.0)) for _ in self.loops]
        self.uv_layers = FakeUVLayers(
            [
                SimpleNamespace(
                    name=item,
                    data=[SimpleNamespace(uv=(0.0, 0.0), pin_uv=False) for _ in self.loops],
                )
                for item in (uv_layers or [])
            ]
        )
        self.color_attributes = FakeColorAttributes()
        self.shape_keys = None
        self.materials = []
        self.has_custom_normals = False
        self.attributes = FakeAttributes()
        self._pointer = pointer if pointer is not None else id(self)

    def as_pointer(self) -> int:
        return self._pointer


class FakeObject:
    def __init__(
        self,
        name: str,
        object_type: str,
        *,
        data: FakeMesh | SimpleNamespace | None = None,
        parent: FakeObject | None = None,
        location: tuple[float, float, float] = (0.0, 0.0, 0.0),
        rotation_mode: str = "XYZ",
        rotation_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
        rotation_quaternion: tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0),
        rotation_axis_angle: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 0.0),
        scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
        pointer: int | None = None,
        modifiers: list[SimpleNamespace] | None = None,
        material_slots: list[object] | None = None,
        vertex_groups: list[object] | None = None,
    ) -> None:
        self.name = name
        self.type = object_type
        self.data = data
        self.parent = parent
        self.location = location
        self.rotation_mode = rotation_mode
        self.rotation_euler = rotation_euler
        self.rotation_quaternion = rotation_quaternion
        self.rotation_axis_angle = rotation_axis_angle
        self.scale = scale
        self.matrix_local = translation_matrix(*location)
        self.matrix_world = translation_matrix(*location)
        self.matrix_parent_inverse = IDENTITY
        self.modifiers = modifiers or []
        self.material_slots = material_slots or []
        self.vertex_groups = vertex_groups or []
        self.animation_data = None
        self.constraints = []
        self._pointer = pointer if pointer is not None else id(self)

    def as_pointer(self) -> int:
        return self._pointer

    def keys(self) -> list[str]:
        return []


def cube_mesh(*, name: str = "CubeMesh", pointer: int = 100) -> FakeMesh:
    return FakeMesh(
        name,
        [
            (-1.0, -1.0, -1.0),
            (1.0, -1.0, -1.0),
            (1.0, 1.0, -1.0),
            (-1.0, 1.0, -1.0),
            (-1.0, -1.0, 1.0),
            (1.0, -1.0, 1.0),
            (1.0, 1.0, 1.0),
            (-1.0, 1.0, 1.0),
        ],
        [
            (0, 1),
            (1, 2),
            (2, 3),
            (3, 0),
            (4, 5),
            (5, 6),
            (6, 7),
            (7, 4),
            (0, 4),
            (1, 5),
            (2, 6),
            (3, 7),
        ],
        [
            [0, 1, 2, 3],
            [4, 7, 6, 5],
            [0, 4, 5, 1],
            [1, 5, 6, 2],
            [2, 6, 7, 3],
            [3, 7, 4, 0],
        ],
        pointer=pointer,
    )
