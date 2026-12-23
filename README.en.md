# FBX to Blender Python

[日本語](README.md)

A general-purpose tool that inspects an FBX file and generates a Python script that can reconstruct the original 3D model in Blender.

The goal is to extract vertices, faces, materials, bones, weights, and related data, then generate reconstruction code that uses the Blender Python API (`bpy`). The project does not emit a script that merely imports the original FBX.

Clothing generation and avatar-specific features are out of scope.

## Current status

Blender CLI, FBX round-trip of an original test model, the FBX importer, the intermediate representation, mesh extraction, mesh reconstruction code generation, transform and hierarchy restoration, UV, normal, and color attribute restoration, and material and texture restoration have been verified on Blender 5.3.1. Armature and bone restoration, and vertex group and skinning weight restoration, have also been verified. Unverified features are not reported as working. See [docs/importer.md](docs/importer.md), [docs/intermediate_representation.md](docs/intermediate_representation.md), [docs/mesh_extraction.md](docs/mesh_extraction.md), [docs/code_generation.md](docs/code_generation.md), [docs/transform_reconstruction.md](docs/transform_reconstruction.md), [docs/surface_attributes.md](docs/surface_attributes.md), [docs/material_texture_reconstruction.md](docs/material_texture_reconstruction.md), [docs/armature_reconstruction.md](docs/armature_reconstruction.md), and [docs/weight_reconstruction.md](docs/weight_reconstruction.md).

## Supported environment

| Item | Details |
|---|---|
| Verified Blender | 5.3.1 (Windows / Steam) |
| Python bundled with Blender | 3.13.13 |
| Initial validation target | Blender 4.5 LTS (not installed, not verified) |
| Development Python | 3.11 or later. Local installs confirmed: 3.12.10, 3.13.7, and Anaconda 3.14.6 |
| OS | CLI verified on Windows |

See [docs/environment.md](docs/environment.md) for details.

## Specifying the Blender executable

The path is not hardcoded. Resolution order is a CLI argument, the `BLENDER_EXECUTABLE` environment variable, then `blender` on `PATH`.

```powershell
$env:BLENDER_EXECUTABLE = "C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe"
& $env:BLENDER_EXECUTABLE --background --factory-startup --python-expr "import bpy; print(bpy.app.version_string)"
```

## Usage

Generate a reconstruction script from an FBX file:

```bash
blender --background --python main.py -- \
  --input model.fbx \
  --output model.py
```

The generated script runs inside Blender on its own, without the original FBX file:

```bash
blender --background --python-exit-code 1 --python model.py
```

On Windows, pass the full path to `blender.exe`.

Intermediate data can be written as JSON with `--output-ir`. A reconstruction script can also be generated from IR JSON without Blender.

```powershell
& $env:BLENDER_EXECUTABLE --background --factory-startup --python main.py -- --input model.fbx --output-ir model.json
python main.py --input-ir model.json --output model.py
```

## Pipeline

1. Load the FBX in Blender background mode
2. Inspect the imported objects
3. Extract mesh, armature, and related data
4. Convert the extracted data into an intermediate structure
5. Generate reconstruction code that uses `bpy`
6. Write a Python script
7. Run the generated code in a new Blender scene
8. Compare the original model with the reconstructed model

Extraction and code generation are kept separate. See [docs/architecture.md](docs/architecture.md) and [docs/roadmap.md](docs/roadmap.md).

## Development

```bash
python -m pip install -e ".[dev]"
python -m pytest tests/unit
```

When Blender is available:

```powershell
$env:BLENDER_EXECUTABLE = "C:\path\to\blender.exe"
python -m pytest tests/integration
```

Unit tests that do not depend on Blender are separated from integration tests that run inside Blender. If Blender cannot be found, integration tests skip with a reason. Test models are generated dynamically with Blender Python. Commercial avatars and third-party FBX files are not stored in this repository.

## License and input models

The tool itself is licensed under the [MIT License](LICENSE). The MIT License applies only to the tool.

Input FBX files, generated scripts, and extracted data remain subject to the original model's terms of use. Models that the user did not specify are not sent to external services. Input processing is intended to stay on the local machine.
