# 3ds Max - Batch Exporter

A free batch FBX exporter for Autodesk 3ds Max. It exports each selected object to its own FBX file, moved to the world origin by its pivot, without changing your scene.

Pure Python: no plugins to compile and no external packages to install.

<img src="MBE_v0_2_2.jpg" alt="Max Batch Exporter dialog" width="600">

## Features

- **One FBX per object**: each selected object is copied, moved to world origin (0, 0, 0) by its pivot, exported, and the copy deleted.
- **Scene stays untouched**: originals never move, temporary copies are always cleaned up (even if an export fails), and your selection is restored afterwards.
- **Clean filenames**: strips the trailing `_NNN` that Max adds (`e1u1Rm1_Wall2M_022` → `e1u1Rm1_Wall2M.fbx`) and replaces characters Windows doesn't allow in filenames.
- **Collision handling**: if a file already exists, or two objects end up with the same name, choose Overwrite or Skip, with an "Apply to all" option.
- **Full FBX options**: geometry, cameras, lights, units, up axis, embedded media and file format, with sensible defaults.
- **Live log**: per-object results and a summary of exported, skipped and failed objects.
- **Dark UI** that matches 3ds Max.

## Compatibility

| 3ds Max | Python | Qt binding | Status |
|---|---|---|---|
| 2022 | 3.7 | PySide2 | Expected to work (untested) |
| 2023 | 3.9 | PySide2 | Expected to work (untested) |
| 2024 | 3.10 | PySide2 | Tested |
| 2025 | 3.11 | PySide6 | Expected to work (untested) |
| 2026 | 3.11 | PySide6 | Tested |
| 2027 | — | PySide6 | Expected to work (untested) |

The same script runs on all of these: it uses PySide6 where available and falls back to PySide2.

## Installation

1. Download `max_batch_export.py`.
2. Save it anywhere, for example:

    ```
    C:\Users\YourName\Documents\3dsMax\scripts\max_batch_export.py
    ```

3. In 3ds Max, open **Scripting > MAXScript Listener** (F11), switch to the **Python** tab, and run:

    ```python
    import sys
    sys.path.append(r"C:\Users\YourName\Documents\3dsMax\scripts")
    import max_batch_export
    max_batch_export.show_ui()
    ```

    Replace the path with the folder you saved the script in.

    Or, as us regular humans do, after opening press Ctrl+E to 'Evaluate all'. You could just copy this to a toolbar and save it.

To reopen the dialog later in the same session:

```python
max_batch_export.show_ui()
```

## Usage

1. **Select objects** in Max, either before opening the dialog or with **Choose from scene...**, which lets you make a selection and confirm your settings before exporting.
2. **Choose an output folder.**
3. **Check the FBX options.** The defaults suit most game-asset workflows.
4. **Click Export.**

## FBX options

| Section | Option | Default |
|---|---|---|
| Geometry | Smoothing groups | On |
| | Turbosmooth | Off |
| | Preserve instances | On |
| | Selection sets | Off |
| | Convert deforming dummies to bones | On |
| | Triangulate | Off |
| | Preserve edge orientation | On |
| Include | Cameras | On |
| | Lights | On |
| Units | Automatic | On |
| | Scene units (when Automatic is off) | Centimeters |
| Axis conversion | Up axis | Z-up |
| Media / format | Embed media (textures) | On |
| | ASCII format | Off (binary) |

FBX files are written in FBX 2014/2015 format for broad engine compatibility.

**Note:** Max's FBX exporter stores its settings globally. After using this tool, Max's own **File > Export > FBX** dialog will show the last settings used.

## Filename rules

| Object name | Exported file |
|---|---|
| `e1u1Rm1_Wall2M_022` | `e1u1Rm1_Wall2M.fbx` |
| `Wall2M_022_017` | `Wall2M_022.fbx` (only the last `_NNN` is removed) |
| `Wall2M` | `Wall2M.fbx` (no suffix, unchanged) |
| `_022` | Skipped, with a warning (name would be empty) |

## Troubleshooting

- **`No module named 'PySide2'`**: you're running a version older than 0.2.2 in Max 2025 or later. Update to the latest script.
- **`Could not configure FBX exporter`** in the log: an FBX exporter setting wasn't recognized by your version of Max. Please open an issue with the full log and your Max version.
- **Changes to the script don't take effect**: Python caches the module. Reload it:

    ```python
    import importlib, max_batch_export
    importlib.reload(max_batch_export)
    max_batch_export.show_ui()
    ```

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## Author

Richard Throgmorton — [MakIt3D.com](https://makit3d.com)

## License

MIT License — free to use, modify and distribute.
