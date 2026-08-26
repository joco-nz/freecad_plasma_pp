# FreeCAD Plasma Post Processor for LinuxCNC

CNC plasma post-processors for FreeCAD CAM and LinuxCNC/Plasmac.

## Overview

This project provides FreeCAD Path/CAM post-processor plugins that generate G-code for Linuxcnc plasma cutting machines. The primary post-processor targets Monokrom Plasma running on LinuxCNC.

The supplied PP(s) are of type 'Machine', which means that you will be using a version of FreeCAD that supports Machine definitions under CAM.

## Files

The Samples are used to inform the development of the primary PPs. At this point  Monokrom Plasma is the only supplied PP.

| File                                | Description                                                                                                                |
| ----------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| `monokrom_plasma_post.py`           | **Main post** — Monokrom Plasma on LinuxCNC with magic comments, HAL feed rates, material type mapping, and cut statistics |
| `Samples/generic_plasma_post.py`    | Generic plasma/laser/waterjet post — torch Z-control, pierce/cooling delays, mark-entry-only, rapid-feed dry run           |
| `Samples/linuxcnc_post.py`          | LinuxCNC 3-axis mill post — path blending (G61/G61.1/G64), rigid tapping (G33.1)                                           |
| `Samples/LinuxCNC_Monokrom.scpost`  | SheetCam Lua post — produces the same magic-comment format as the FreeCAD Monokrom post                                    |
| `Samples/single_circle.ngc`         | Sample G-code output                                                                                                       |
| `Samples/hole_test_sketchbasic.ngc` | Sample G-code output                                                                                                       |
| `Tests/`                            | pytest test suite — 46 tests across 5 test files                                                                           |

## Installation

Copy `monokrom_plasma_post.py` to your FreeCAD macros directory. The sample below is using the 26.3 version of FreeCAD:

```
~/.local/share/FreeCAD/v26-3/Macro/monokrom_plasma_post.py
```

The post will then appear in FreeCAD's Path Workbench post-processor selector as **Monokrom Plasma** or **Monokrom_Plasma**.

## Usage

1. Create a CAM job in FreeCAD's Path Workbench
2. Select the Machine that **Monokrom Plasma** has been associated with as the post-processor
3. Configure tool parameters (pierce delay, feed rate, cut height, etc.)
4. Post-process to generate `.ngc` G-code

### Monokrom Magic Comment

Each operation starts with a magic comment containing cutting parameters:

```
(o=0,kw=1.6,ph=3.5,pd=0.3,ch=1.5,fr=1600,mt=6,th=1,cv=107,pe=0,jh=0,jd=0,mc=ms)
```

| Param | Meaning                       | Param | Meaning                  |
| ----- | ----------------------------- | ----- | ------------------------ |
| `kw`  | Kerf width                    | `ph`  | Pierce height            |
| `pd`  | Pierce delay (sec)            | `ch`  | Cut height               |
| `fr`  | Feed rate                     | `mt`  | Material thickness       |
| `th`  | THC on/off                    | `cv`  | Cut volts                |
| `pe`  | End delay                     | `jh`  | Puddle jump height       |
| `jd`  | Puddle jump delay             | `ca`  | Cut amps (optional)      |
| `mc`  | Material type code (optional) | `na`  | Material name (optional) |

### Material Type Mapping

The post auto-detects material type from FreeCAD's material name:

| Code | Material  | Matches                                                             |
| ---- | --------- | ------------------------------------------------------------------- |
| `ms` | Steel     | steel, mild steel, carbon steel, structural steel, hot rolled steel |
| `ss` | Stainless | stainless, 304, 316, 304l, 316l                                     |
| `al` | Aluminium | aluminium, aluminum, 5052, 6061                                     |
| `cp` | Copper    | copper                                                              |
| `br` | Brass     | brass                                                               |

## Testing

Tests must run inside FreeCAD's environment:

```bash
./Tests/run_tests.py
```

The runner sets the FreeCAD PYTHONPATH and delegates to pytest. Tests cover:
- Post loading and initialization
- Magic comment format and parameter validation
- HAL feed references, torch commands, statistics
- Material type mapping (all 19 entries, 5 codes)
- Edge cases: arc statistics, suppress_z, sanity checks, multiple operations

## Development

### Environment

This project uses an extracted FreeCAD AppImage at `~/freecad_env`:

- Python interpreter: `~/freecad_env/usr/bin/python` (Python 3.11)
- **Do not use system `python3`** — it cannot import FreeCAD modules

### Linting & Type Checking

```bash
# Linting (ruff, syntax only)
ruff check

# Type checking (ty, requires FreeCAD env configured in openCode.json)
ty
```

### Architecture

All posts inherit from `Path.Post.Processor.PostProcessor` and are **not standalone scripts**. They are loaded by FreeCAD's CAM engine. Key patterns:

- **Property schemas** — defined in `get_property_schema()` and `get_common_property_schema()`
- **Transformations** — applied in `_expand_postprocessor_commands()` between post-processing stages
- **Sanity checks** — `get_sanity_checks(job)` returns warnings about material thickness, feed rates, etc.

### License

LGPL-2.1-or-later (see individual file headers)
