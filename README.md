# FreeCAD Plasma Post Processor for LinuxCNC

CNC plasma post-processors for FreeCAD CAM and LinuxCNC/Plasmac.

## Overview

This project provides FreeCAD Path/CAM post-processor plugins that generate G-code for LinuxCNC plasma cutting machines. The primary post-processor targets Monokrom Plasma running on LinuxCNC.

This project uses the `Machine` post type, which requires a version of FreeCAD that supports Machine definitions under the CAM Path workbench.

## Directory Structure

```
plasma_pp/
├── monokrom_plasma_post.py        ← Main post-processor (copy this to FreeCAD)
├── README.md                      ← This file — user documentation
├── DESIGN.md                      ← Architecture, testing, development details
├── AGENTS.md                      ← Developer/AI agent instructions
├── Samples/                       ← Reference posts and sample output
│   ├── generic_plasma_post.py     ← Generic plasma/laser/waterjet reference
│   ├── linuxcnc_post.py           ← LinuxCNC 3-axis mill reference
│   ├── LinuxCNC_Monokrom.scpost   ← SheetCam equivalent (independently maintained)
│   ├── single_circle.ngc          ← Sample G-code output
│   └── hole_test_sketchbasic.ngc  ← Sample G-code output
├── Tests/                         ← Test suite (46 tests across 5 files)
│   ├── run_tests.py               ← Test runner (FreeCAD env setup)
│   ├── conftest.py                ← Shared fixtures and assertion helpers
│   ├── test_*.py                  ← Test modules
│   └── fixtures/                  ← Hand-crafted .FCStd files + programmatic builders
├── ruff.toml                      ← Linting config
├── ty.toml                        ← Type checking config
└── openCode.json                  ← LSP environment config
```

**Notes:**
- `Samples/` posts are reference implementations, not test targets
- `Tests/` is the source of truth for post-processor behavior
- `AGENTS.md` contains developer and AI agent instructions

## Installation

Copy `monokrom_plasma_post.py` to your FreeCAD macros directory. The path depends on your FreeCAD version:

```
~/.local/share/FreeCAD/v26-3/Macro/monokrom_plasma_post.py
~/.local/share/FreeCAD/v26-2/Macro/monokrom_plasma_post.py
```

The post will then appear in FreeCAD's Path Workbench post-processor selector as **Monokrom Plasma** or **Monokrom_Plasma** when associated with a Machine definition.

**Requirements:**
- FreeCAD version supporting Machine definitions under the CAM Path workbench
- LinuxCNC with PlasmaC configuration on the target machine

## Usage

1. Create a CAM job in FreeCAD's Path Workbench
2. Select the Machine that **Monokrom Plasma** has been associated with as the post-processor
3. Configure tool parameters (pierce delay, feed rate, cut height, etc.)
4. Configure post properties (Z suppression, line numbers, tool change mode)
5. Post-process to generate `.ngc` G-code

> **Tool change mode:** By default (`Output Tool Change Commands` = False), the post injects the magic comment and suppresses `M6` commands. Enable tool change mode to output `Tx M6` commands instead — the magic comment is skipped and Monokrom derives parameters from the tool number.

## Parameter Sourcing

Each cutting parameter follows a **fallback chain**. The first non-zero, non-empty value found is used:

```
1. Operation property (item.StartDepth / item.FinalDepth)
2. Operation's Base property (item.Base.StartDepth / item.Base.FinalDepth)
3. Operation's proxy property (item.Proxy.StartDepth / item.Proxy.FinalDepth)
4. Plasma VarSet variable (see "Plasma VarSet" below)
5. Hardcoded default value
```

Values of 0 or negative are treated as "not set" and trigger the next fallback level.

### Parameter Mapping

| Magic Param | Sourced From | Default |
|-------------|--------------|---------|
| `ph` (pierce height) | `StartDepth` | 3.5 mm |
| `ch` (cut height) | `FinalDepth` | 1.5 mm |
| `kw` (kerf width) | Tool `Diameter` | 1.5 mm |
| `fr` (feed rate) | ToolController `HorizFeed` (mm/s → mm/min) | 1600 mm/min |
| `pd` (pierce delay) | Post property `Pierce Delay` | 300 ms (0.3 s) |
| `mt` (material thickness) | Job `Stock.Thickness` | 8.0 mm |
| `th` (THC on/off) | Tool `THCEnable` → Post property `Default THC State` | True (1) |
| `cv` (cut volts) | Tool `CutVolts` | 99 |
| `pe` (end delay) | Tool `EndDelay` | 0 |
| `jh` (puddle jump height) | Tool `PuddleJumpHeight` | 0 |
| `jd` (puddle jump delay) | Tool `PuddleJumpDelay` | 0 |
| `ca` (cut amps) | Tool `CutAmps` | Omitted if unset |
| `mc` (material type code) | Material name → `MATERIAL_TYPE_MAP` | Omitted if unset |
| `na` (material name) | Job `Material.Name` or `Stock.Material` | Omitted if unset |

## Monokrom Magic Comment

Each operation starts with a magic comment containing cutting parameters:

```
(o=0,kw=1.6,ph=3.5,pd=0.3,ch=1.5,fr=1600,mt=6,th=1,cv=107,pe=0,jh=0,jd=0,mc=ms)
```

| Param | Meaning | Param | Meaning |
|-------|---------|-------|---------|
| `kw` | Kerf width | `ph` | Pierce height |
| `pd` | Pierce delay (sec) | `ch` | Cut height |
| `fr` | Feed rate | `mt` | Material thickness |
| `th` | THC on/off | `cv` | Cut volts |
| `pe` | End delay | `jh` | Puddle jump height |
| `jd` | Puddle jump delay | `ca` | Cut amps (optional) |
| `mc` | Material type code (optional) | `na` | Material name (optional) |

**THC state (`th`)** precedence: tool's `THCEnable` property → `Default THC State` post property.

**Injection:** The magic comment is injected once per job before the first operation. It is **skipped** when `Output Tool Change Commands` is enabled (tool change mode outputs `Tx M6` instead).

**Parameter order:** `XYZABCIJFSTQRLHDP` — LinuxCNC does not want `K` on XY-plane arcs. See [DESIGN.md](DESIGN.md) for details.

## Material Type Mapping

The post auto-detects material type from FreeCAD's material name using case-insensitive exact match, then word-boundary partial match, then falls back to the configurable default code:

| Code | Material | Matches |
|------|----------|---------|
| `ms` | Steel | steel, mild steel, carbon steel, structural steel, hot rolled steel, low carbon steel |
| `ss` | Stainless | stainless, stainless steel, 304, 304l, 316, 316l |
| `al` | Aluminium | aluminium, aluminum, aluminum alloy, 5052, 6061 |
| `cp` | Copper | copper |
| `br` | Brass | brass |

Unrecognized material names use the `Default Material Type Code` property (default `ms`). A sanity check squawk is emitted when the material is not recognized.

## Plasma VarSet

When operation-level values (StartDepth, FinalDepth) are 0 or unset, and tool-level values (diameter) are unavailable, the post-processor falls back to a document-level **App::VarSet** object.

### Identification

- Must be an `App::VarSet` document object
- Its `Label` property must be set to `"Plasma"` (internal `Name` can be anything)
- Must be a direct child of the document containing the Job (same level as the Job)

### Variables

All variables are plain floats:

| Variable | Purpose | Used As Fallback For |
|----------|---------|---------------------|
| `PierceHeight` | Pierce height | StartDepth |
| `CutHeight` | Cut height | FinalDepth |
| `KerfWidth` | Kerf width | Tool Diameter |
| `MaterialThickness` | Material thickness | Job Stock Thickness |

### When It's Used

The VarSet is consulted when all higher-priority sources return 0 or negative values. This is useful for setting default values at the document level that apply across multiple operations without repeating them in each operation's settings.

See [DESIGN.md](DESIGN.md) for the full fallback chain and implementation details.

## Post Properties

| Property | Type | Default | Description |
|----------|------|---------|-------------|
| `Pierce Delay` | integer (ms) | 300 | Delay after torch ignites before cutting. Range: 0–10000 |
| `Default THC State` | bool | True | Default THC on/off in magic comment |
| `Include Material Name` | bool | False | Add `na=` parameter to magic comment |
| `Include Material Type Code` | bool | True | Add `mc=` parameter to magic comment |
| `Default Material Type Code` | string | `ms` | Fallback when material name not recognized |
| `Output Line Numbers` | bool | False | Prefix each G-code block with `Nxxxx` |
| `Suppress Z-axis Output` | bool | True | Strip Z/F from all moves (plasma cutting). Set False for drilling/scribing |
| `Z-Suppression Exceptions` | string | — | Comma-separated operation labels to keep Z (e.g. `Drill,Hole`) |
| `Output Tool Change Commands` | bool | False | When True: outputs `Tx M6` and skips magic comment. When False (default): injects magic comment |

### Runtime vs Persistent Properties

Properties marked as **runtime** only appear on the post-process Overview tab and are written to `.postprocessor_properties` — they are not saved in the `.FCStd` file:

- `Pierce Delay`
- `Default THC State`
- `Output Line Numbers`
- `Suppress Z-axis Output`
- `Z-Suppression Exceptions`
- `Output Tool Change Commands`

Properties without the runtime flag are **persistent** and saved in `PostProcessorPropertyOverrides` JSON within the `.FCStd` file:

- `Include Material Name`
- `Include Material Type Code`
- `Default Material Type Code`

## Preamble & Postamble

The post injects LinuxCNC-specific commands dynamically at runtime. The property schema defaults are empty strings — the actual content is assembled in `_expand_prefix()` and `_set_postamble()`.

### Preamble

```
;
;begin pre-amble
G40 (cutter compensation: off)
G90 (distance mode: absolute)
M52 P1 (adaptive feed: on)
M65 P2 (enable THC)
M65 P3 (enable torch)
M68 E3 Q0 (velocity 100%)
G21 (units: metric)
G64 P0.0254 Q0.025 (tracking tolerances: 0.0254mm)
```

| Command | Purpose |
|---------|---------|
| `G40` | Cutter compensation off |
| `G90` | Absolute distance mode |
| `M52 P1` | Adaptive feed rate on |
| `M65 P2` | Enable THC (Torch Height Control) |
| `M65 P3` | Enable torch |
| `M68 E3 Q0` | Velocity 100% |
| `G21` | Metric units (`G20` for imperial) |
| `G64 P0.0254 Q0.025` | Path blending with tracking tolerances |

### Postamble

```
;
;begin post-amble
G40 (cutter compensation: off)
G90 (distance mode: absolute)
M65 P2 (enable THC)
M65 P3 (enable torch)
M68 E3 Q0 (velocity 100%)
M5 $-1 (backup stop)
;
M159 P601 Q0 (Reset pierce mode to normal)
;begin statistics
 ;Pierces = N
 ;   Cuts = N,    Length = Xmm
;end statistics
;
M30 (end program)
```

| Command | Purpose |
|---------|---------|
| Same G-codes as preamble | Teardown sequence |
| `M5 $-1` | Backup stop |
| `M159 P601 Q0` | Reset pierce mode to normal (Monokrom-specific) |
| Statistics section | Dynamically generated pierce count and cut length |
| `M30` | Program end |

## Troubleshooting

### Torch won't ignite on first Z move

**Cause:** `_last_z` was previously initialized to `None`. This was a bug (fixed) — if you encounter this with an older version, ensure `Suppress Z-axis Output` is set correctly for your operation.

**Fix:** Update to the latest post-processor. Verify Z heights are set correctly on the operation.

### Wrong material type code

**Cause:** Material name in FreeCAD doesn't match any entry in `MATERIAL_TYPE_MAP`.

**Fix:**
1. Check the material name in FreeCAD's Material property
2. Compare against the Material Type Mapping table above
3. Set `Default Material Type Code` to the desired fallback code
4. Or add a matching name to the FreeCAD material (e.g., rename "Mild Steel" → "steel" for exact match)

### VarSet not being read

**Cause:** The VarSet object is not properly identified by the post-processor.

**Fix:**
1. Verify the VarSet's `Label` property is exactly `"Plasma"` (case-sensitive)
2. Verify it is an `App::VarSet` type object
3. Verify it is a direct child of the document (same level as the Job)
4. Check that variable values are non-zero floats

### Blank G0 or G1 lines in output

The post-processor suppresses bare `G0` and `G1` commands (with no parameters) — these are artifacts of Z/F parameter stripping. If you see them, check for geometry issues in the CAM sketch.

### Sanity check warnings

The post-processor emits squawks (warnings) during sanity checks:
- **Pierce delay too short:** The recommended delay is calculated based on material thickness and (if available) cut amperage. Increase `Pierce Delay` property or verify tool settings.
- **Material not recognized:** The material name doesn't match any entry in `MATERIAL_TYPE_MAP`. See Material Type Mapping section above.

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

See [DESIGN.md](DESIGN.md) for full testing details including fixture strategy and assertion rules.

## Development

See [DESIGN.md](DESIGN.md) for:
- Architecture and implementation patterns
- Development environment (FreeCAD AppImage wrapper)
- Linting (ruff) and type checking (ty)
- Testing strategy and framework
- File/directory structure from a technical perspective
