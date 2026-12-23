# FBX to Blender Python

[日本語](README.md)

A general-purpose tool that inspects an FBX file and generates a Python script that can reconstruct the original 3D model in Blender.

The goal is to extract vertices, faces, materials, bones, weights, and related data, then generate reconstruction code that uses the Blender Python API (`bpy`). The project does not emit a script that merely imports the original FBX.

Clothing generation and avatar-specific features are out of scope.

## Current status

This repository currently contains the initial project layout only. Conversion is not implemented. Unverified features are not reported as working.

## Supported environment

| Item | Details |
|---|---|
| Initial validation target | Blender 4.5 LTS |
| Blender found locally | 5.3.1 (Steam, `C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe`) |
| Python bundled with Blender | 3.13.13 |
| Development Python | 3.11 or later. Local installs confirmed: 3.12.10, 3.13.7, and Anaconda 3.14.6 |
| OS | Includes Windows. The CLI assumes `blender --background` |

Blender 4.5 LTS is not installed on this machine. Conversion has not been verified on any Blender version yet.

## Intended usage

After conversion is implemented, the planned commands are:

```bash
blender --background --python main.py -- \
  --input model.fbx \
  --output model.py
```

The generated script is intended to run without the original FBX file:

```bash
blender --background --python model.py
```

On Windows, pass the full path to `blender.exe`.

The current `main.py` accepts arguments and exits with a message that conversion is not implemented.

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

Unit tests that do not depend on Blender are separated from integration tests that run inside Blender. Test models are generated dynamically with Blender Python whenever possible. Commercial avatars and third-party FBX files are not stored in this repository.

## License and input models

The tool itself is licensed under the [MIT License](LICENSE). The MIT License applies only to the tool.

Input FBX files, generated scripts, and extracted data remain subject to the original model's terms of use. Models that the user did not specify are not sent to external services. Input processing is intended to stay on the local machine.
