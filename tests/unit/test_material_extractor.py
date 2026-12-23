from types import SimpleNamespace

from extraction_fakes import FakeObject, cube_mesh

from fbx_to_blender_python.extractors.scene import SceneExtractor
from fbx_to_blender_python.validator import validate_scene


class FakeMaterial:
    def __init__(self, name: str, pointer: int) -> None:
        self.name = name
        self._pointer = pointer
        self.diffuse_color = (0.2, 0.3, 0.4, 0.5)
        self.metallic = 0.1
        self.roughness = 0.6
        self.use_backface_culling = True
        self.node_tree = None
        self.animation_data = None

    def as_pointer(self) -> int:
        return self._pointer


def test_slots_and_indices_are_extracted() -> None:
    mesh = cube_mesh()
    red = FakeMaterial("Red", 10)
    blue = FakeMaterial("Blue", 11)
    mesh.materials = [red, None, red]
    for index, polygon in enumerate(mesh.polygons):
        polygon.material_index = index % 3
    first = FakeObject("A", "MESH", data=mesh, pointer=1)
    first.material_slots = [
        SimpleNamespace(link="DATA", material=red),
        SimpleNamespace(link="DATA", material=None),
        SimpleNamespace(link="DATA", material=red),
    ]
    second = FakeObject("B", "MESH", data=mesh, pointer=2)
    second.material_slots = [
        SimpleNamespace(link="OBJECT", material=blue),
        SimpleNamespace(link="DATA", material=None),
        SimpleNamespace(link="DATA", material=red),
    ]
    scene = SceneExtractor().extract_objects([first, second], source_format="BLEND")
    assert validate_scene(scene).ok
    names = {material.material_id: material.name for material in scene.materials}
    assert sorted(names.values()) == ["Blue", "Red"]
    mesh_data = scene.meshes[0]
    assert [names.get(slot.material_id) for slot in mesh_data.material_slots] == ["Red", None, "Red"]
    assert mesh_data.material_slots[0].material_id == mesh_data.material_slots[2].material_id
    assert mesh_data.material_indices == [index % 3 for index in range(len(mesh.polygons))]
    objects = {obj.name: obj for obj in scene.objects}
    assert objects["B"].material_slot_bindings[0].link == "OBJECT"
    assert names[objects["B"].material_slot_bindings[0].material_id] == "Blue"
    red_data = next(material for material in scene.materials if material.name == "Red")
    assert red_data.nodes_enabled is False
    assert red_data.nodes == []
    assert red_data.viewport_color == (0.2, 0.3, 0.4, 0.5)
    assert red_data.use_backface_culling is True
    assert mesh_data.unsupported["materials"]["status"] == "EXTRACTED"
    assert "MATERIALS_NOT_EXTRACTED" not in {item.code for item in scene.diagnostics}
