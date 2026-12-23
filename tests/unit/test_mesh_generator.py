import ast

import pytest
from fake_bpy import run_generated
from ir_builders import mesh_object, ngon_mesh, quad_mesh, triangle_mesh

from fbx_to_blender_python.generators import GenerationError, MeshCodeGenerator, PythonScriptGenerator
from fbx_to_blender_python.schema import MeshData, SceneData, make_id


def _scene(*meshes: MeshData) -> SceneData:
    objects = [
        mesh_object(index=index, name=f"Object{index}", mesh_id=mesh.mesh_id)
        for index, mesh in enumerate(meshes)
    ]
    return SceneData(objects=objects, meshes=list(meshes))


def _mesh_literals(source: str, function_name: str = "_build_mesh_0000") -> dict:
    tree = ast.parse(source)
    function = next(
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == function_name
    )
    values = {}
    for node in function.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in {"vertices", "edges", "faces", "smooth_flags"}:
                values[name] = ast.literal_eval(node.value)
    return values


def _generated_mesh(scene: SceneData, mesh_id: str = "mesh-0000"):
    namespace, _ = run_generated(PythonScriptGenerator().generate(scene))
    return namespace["create_meshes"]()[mesh_id]


def test_single_mesh_generation() -> None:
    mesh = triangle_mesh(name="TriangleMesh")
    source = PythonScriptGenerator().generate(_scene(mesh))
    literals = _mesh_literals(source)
    assert literals["vertices"] == [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    assert literals["edges"] == [(0, 1), (1, 2), (2, 0)]
    assert literals["faces"] == [(0, 1, 2)]
    assert literals["smooth_flags"] == [False]
    assert "bpy.data.meshes.new('TriangleMesh')" in source
    assert "mesh.from_pydata(vertices, edges, faces)" in source
    assert "mesh.update()" in source
    assert "meshes['mesh-0000'] = mesh" in source


def test_mesh_generator_fragment_is_indented_body() -> None:
    fragment = MeshCodeGenerator().generate(quad_mesh())
    assert fragment.endswith("\n")
    for line in fragment.splitlines():
        if line:
            assert line.startswith("    ")
    function = MeshCodeGenerator().generate_function(quad_mesh(), 3)
    assert function.startswith("def _build_mesh_0003(meshes):\n")


def test_multiple_meshes() -> None:
    first = triangle_mesh(mesh_id=make_id("mesh", 0), name="First")
    second = quad_mesh(mesh_id=make_id("mesh", 1), name="Second")
    source = PythonScriptGenerator().generate(_scene(first, second))
    assert source.count("bpy.data.meshes.new(") == 2
    assert _mesh_literals(source, "_build_mesh_0001")["faces"] == [(0, 1, 2, 3)]
    _, fake = run_generated(source)
    assert [mesh["fbx_to_blender_mesh_id"] for mesh in fake.data.meshes] == ["mesh-0000", "mesh-0001"]
    assert [mesh.name for mesh in fake.data.meshes] == ["First", "Second"]


def test_empty_mesh() -> None:
    mesh = MeshData(mesh_id="mesh-0000", name="Empty")
    source = PythonScriptGenerator().generate(_scene(mesh))
    assert "vertices = []" in source
    assert "edges = []" in source
    assert "faces = []" in source
    assert "smooth_flags = []" in source
    rebuilt = _generated_mesh(_scene(mesh))
    assert rebuilt.vertices == []
    assert rebuilt.polygons == []


def test_isolated_vertices() -> None:
    mesh = MeshData(
        mesh_id="mesh-0000",
        name="Loose",
        vertices=[(0.0, 0.0, 0.0), (1.0, 2.0, 3.0), (-4.0, 5.0, 6.5)],
    )
    rebuilt = _generated_mesh(_scene(mesh))
    assert rebuilt.vertices == mesh.vertices
    assert rebuilt.edges == []
    assert rebuilt.polygons == []


def test_isolated_edges() -> None:
    mesh = MeshData(
        mesh_id="mesh-0000",
        name="Wires",
        vertices=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0)],
        edges=[(0, 1), (1, 2)],
    )
    source = PythonScriptGenerator().generate(_scene(mesh))
    assert _mesh_literals(source)["edges"] == [(0, 1), (1, 2)]
    rebuilt = _generated_mesh(_scene(mesh))
    assert rebuilt.edges == [(0, 1), (1, 2)]


@pytest.mark.parametrize(
    "builder, size",
    [(triangle_mesh, 3), (quad_mesh, 4), (ngon_mesh, 5)],
)
def test_face_sizes_are_preserved(builder, size) -> None:
    mesh = builder()
    if not mesh.smooth_flags:
        mesh.smooth_flags = [False] * len(mesh.faces)
    rebuilt = _generated_mesh(_scene(mesh))
    assert [list(polygon.vertices) for polygon in rebuilt.polygons] == mesh.faces
    assert len(rebuilt.polygons[0].vertices) == size


def test_face_order_and_orientation_are_preserved() -> None:
    mesh = quad_mesh()
    mesh.faces = [[0, 3, 2, 1]]
    rebuilt = _generated_mesh(_scene(mesh))
    assert list(rebuilt.polygons[0].vertices) == [0, 3, 2, 1]


def test_mixed_faces_are_not_triangulated() -> None:
    mesh = MeshData(
        mesh_id="mesh-0000",
        name="Mixed",
        vertices=[(float(index), float(index % 2), 0.0) for index in range(7)],
        faces=[[0, 1, 2], [0, 1, 2, 3], [0, 1, 2, 3, 4, 5, 6]],
        smooth_flags=[False, True, False],
    )
    rebuilt = _generated_mesh(_scene(mesh))
    assert [len(polygon.vertices) for polygon in rebuilt.polygons] == [3, 4, 7]


def test_smooth_flags() -> None:
    mesh = quad_mesh()
    mesh.faces = [[0, 1, 2], [0, 2, 3]]
    mesh.material_indices = []
    mesh.smooth_flags = [True, False]
    rebuilt = _generated_mesh(_scene(mesh))
    assert [polygon.use_smooth for polygon in rebuilt.polygons] == [True, False]


def test_smooth_flag_mismatch_is_rejected() -> None:
    mesh = quad_mesh()
    mesh.smooth_flags = [True, False]
    with pytest.raises(GenerationError) as info:
        PythonScriptGenerator().generate(_scene(mesh))
    assert info.value.code == "VALIDATION_FAILED"

    mesh.smooth_flags = []
    with pytest.raises(GenerationError) as info:
        PythonScriptGenerator().generate(_scene(mesh))
    assert info.value.code == "SMOOTH_FLAG_COUNT_MISMATCH"


def test_runtime_smooth_flag_mismatch_raises() -> None:
    namespace, _ = run_generated(PythonScriptGenerator().generate(_scene(quad_mesh())))
    mesh = namespace["create_meshes"]()["mesh-0000"]
    with pytest.raises(RuntimeError):
        namespace["_apply_smooth_flags"](mesh, "mesh-0000", [True, False])


def test_float_values_round_trip() -> None:
    values = [0.1, -0.0, 1e-20, 123456.789, 3.4028234663852886e38, -2.5]
    mesh = MeshData(
        mesh_id="mesh-0000",
        name="Floats",
        vertices=[(values[0], values[1], values[2]), (values[3], values[4], values[5])],
    )
    source = PythonScriptGenerator().generate(_scene(mesh))
    literals = _mesh_literals(source)["vertices"]
    assert literals == mesh.vertices
    assert repr(literals[0][1]) == "-0.0"


def test_integer_coordinates_become_floats() -> None:
    mesh = MeshData(mesh_id="mesh-0000", name="Ints", vertices=[(0, 1, 2)])
    source = PythonScriptGenerator().generate(_scene(mesh))
    assert "(0.0, 1.0, 2.0)" in source


def test_unused_mesh_is_kept() -> None:
    mesh = triangle_mesh()
    source = PythonScriptGenerator().generate(SceneData(meshes=[mesh]))
    assert "mesh.use_fake_user = True" in source
    namespace, _ = run_generated(source)
    assert namespace["create_meshes"]()["mesh-0000"].use_fake_user is True


def test_invalid_mesh_values_are_rejected() -> None:
    mesh = triangle_mesh()
    mesh.vertices[0] = (float("nan"), 0.0, 0.0)
    with pytest.raises(GenerationError):
        PythonScriptGenerator().generate(_scene(mesh))

    mesh = triangle_mesh()
    mesh.edges = [(0, 1, 2)]
    with pytest.raises(GenerationError) as info:
        MeshCodeGenerator().generate(mesh)
    assert info.value.code == "INVALID_EDGE"

    mesh = triangle_mesh()
    mesh.smooth_flags = [1]
    with pytest.raises(GenerationError) as info:
        MeshCodeGenerator().generate(mesh)
    assert info.value.code == "INVALID_BOOL"
