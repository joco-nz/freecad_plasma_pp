# DESIGN — plasma_pp

CNC plasma post-processors for FreeCAD CAM and LinuxCNC/Plasmac.

This document describes the architecture, development environment, testing strategy, and implementation details of the project. For user-facing documentation, see [README.md](README.md).

## Architecture

### Post-Processor Model

All posts inherit from `Path.Post.Processor.PostProcessor` (FreeCAD's CAM Path workbench). They are **not standalone scripts** — they are loaded by FreeCAD's CAM engine at runtime.

```
Path.Post.Processor.PostProcessor
    └── MonokromPlasma (main post)
        ├── Monokrom_Plasma (alias)
        └── Monokromplasma (alias)
```

The `PostProcessorFactory` discovers posts by title-casing the class name. Each post is a single class with:

- `get_common_property_schema()` — overrides base common properties (preamble, postamble, safetyblock, file_extension)
- `get_property_schema()` — returns Monokrom-specific configurable properties
- `init_values()` — initializes values used throughout the postprocessor
- `_expand_postprocessor_commands()` — applies Monokrom-specific transformations
- `get_sanity_checks()` — returns squawks (warnings/notes/cautions)

### POST_TYPE

```python
POST_TYPE = "machine"
```

This requires a FreeCAD version that supports Machine definitions under the CAM Path workbench. The post-processor is selected via the Machine's post-processor configuration, not directly.

### Lifecycle

The post-processor lifecycle follows FreeCAD's Path engine:

1. **`__init__`** — Initialize torch commands, state tracking
2. **`apply_configuration_bundle`** — Apply property overrides from the job
3. **`init_values`** — Set up parameter order, units, precision, line numbers
4. **`reinitialize`** — Trigger the full post-processing pipeline
5. **`export2`** — Returns list of `(section_name, gcode_string)` tuples

### Pipeline Stages

```
Stage 1: Order postables
    ↓
_expand_postprocessor_commands()
    ├── _inject_magic_comment()     — Add (o=0,...) before first operation
    ├── _inject_torch_control()     — Add M3/M5 based on Z movement
    ├── _calculate_statistics()     — Track pierce count, cut length
    └── _set_postamble()            — Append statistics + M30
    ↓
Stage 2: Expand postables to G-code
    ↓
_convert_move()                    — Strip Z/F when suppress_z, suppress blank G0/G1
_convert_spindle_command()         — Convert M3/M5 to Monokrom torch commands
_convert_tool_change()             — Reorder to Tx M6 format
_convert_generic_command()         — Handle HAL feed annotations
    ↓
export2() → [(name, gcode), ...]
```

## Magic Comment Architecture

### Format

```
(o=0,kw=1.6,ph=3.5,pd=0.3,ch=1.5,fr=1600,mt=6,th=1,cv=107,pe=0,jh=0,jd=0,mc=ms)
```

### Required Parameters

| Param | Meaning | Precision |
|-------|---------|-----------|
| `o=0` | Magic comment identifier | — |
| `kw` | Kerf width | 6 decimal places |
| `ph` | Pierce height | 6 decimal places |
| `pd` | Pierce delay (seconds) | 6 decimal places |
| `ch` | Cut height | 6 decimal places |
| `fr` | Feed rate | 6 decimal places |
| `mt` | Material thickness | 6 decimal places |
| `th` | THC on/off (1/0) | — |
| `cv` | Cut volts | integer |
| `pe` | End delay | 6 decimal places |
| `jh` | Puddle jump height | 6 decimal places |
| `jd` | Puddle jump delay | 6 decimal places |

### Optional Parameters

| Param | Meaning | When included |
|-------|---------|---------------|
| `ca` | Cut amps | When tool's `CutAmps` is set |
| `mc` | Material type code | When `Include Material Type Code` property is True |
| `na` | Material name | When `Include Material Name` property is True |

### Parameter Order

The parameter order follows LinuxCNC's expected format: `XYZABCIJFSTQRLHDP`. This is set via:

```python
values["PARAMETER_ORDER"] = "XYZABCIJFSTQRLHDP"
```

LinuxCNC does not want `K` on XY-plane arcs, so the order excludes K for plasma cutting operations.

### Injection

The magic comment is injected once per job by `_inject_magic_comment()` before the first operation's path commands. It is **skipped** when `TOOL_CHANGE` is enabled (tool change mode outputs `Tx M6` instead, and Monokrom derives parameters from the tool number).

### SheetCam Equivalence

`Samples/LinuxCNC_Monokrom.scpost` (SheetCam Lua post) produces the same magic-comment format but is independently maintained. Changes to the format should be applied to both.

## Torch Control

### Mechanism

`_inject_torch_control()` iterates over postables and injects torch ignition/extinguishment commands based on Z-axis movement:

1. `_last_z` is initialized to `cut_height + 5.0` (ensures first Z move triggers ignition)
2. For each command with a Z parameter:
   - If torch is off and Z moves to cut height or below (tolerance 0.01): inject `M3 $0 S1`
   - If torch is on and Z moves above cut height (tolerance 0.01): inject `M5 $0`
3. Torch commands are output via `_convert_spindle_command()` as:
   - `M3 $0 S1` (plasma start)
   - `M5 $0` (plasma end)

### Tool Selector

The `$N` parameter in `M3 $N S1` / `M5 $N` is the Monokrom/PlasmaC tool selector:

| Value | Tool | Status |
|-------|------|--------|
| `$0` | Plasma torch | Implemented |
| `$1` | Marker/scribe tool | Future work (review.md #8c) |
| `$2` | Spot drill tool | Future work (review.md #8d) |

Currently hardcoded to `$0` in `_convert_spindle_command()`.

## Arc Length Calculation

`_calculate_statistics()` computes cut length from G1 linear moves and G2/G3 arcs.

### Linear Moves

For G1 commands during cutting:
```python
dx = x - current_x
dy = y - current_y
cut_length += math.sqrt(dx * dx + dy * dy)
```

### Full Circles

A full circle is detected when the start and end points are within 1e-6 of each other:
```python
start_end_dist = math.sqrt(dx * dx + dy * dy)
if start_end_dist < 1e-6:
    arc_length = 2.0 * math.pi * radius
```

### Partial Arcs

For partial arcs, the angle is computed from the dot product:
```python
cos_theta = (i * (current_x + i - x) + j * (current_y + j - y)) / (radius * radius)
angle = math.acos(cos_theta)
arc_length = radius * angle
```

### Large Arc Detection

G2 (CW) and G3 (CCW) arcs can be either the short arc (< π) or the large arc (> π). The cross product of radius vectors from arc center to start/end determines direction:

```python
cross = j * (x - current_x - i) - i * (y - current_y - j)
```

- **G3 (CCW):** If angle < π and cross < 0, use `2π - angle` (large arc)
- **G2 (CW):** If angle < π and cross > 0, use `2π - angle` (large arc)

This geometry is tested by `Tests/test_programmatic_fixtures.py` with parametrized arc scenarios including off-origin start points.

## Material Type Detection

### Mapping

`MATERIAL_TYPE_MAP` (monokrom_plasma_post.py:99-119) maps FreeCAD material names to Monokrom material type codes:

| Code | Material | Entries |
|------|----------|---------|
| `ms` | Steel | `steel`, `mild steel`, `carbon steel`, `structural steel`, `hot rolled steel`, `low carbon steel` |
| `ss` | Stainless | `stainless`, `stainless steel`, `304`, `304l`, `316`, `316l` |
| `al` | Aluminium | `aluminium`, `aluminum`, `aluminum alloy`, `5052`, `6061` |
| `cp` | Copper | `copper` |
| `br` | Brass | `brass` |

Total: 19 entries, 5 codes.

### Lookup Algorithm

`_get_material_type_code()` uses a three-stage lookup:

1. **Exact match** — case-insensitive comparison against `MATERIAL_TYPE_MAP` keys
2. **Partial match** — word-boundary regex search (`\b{key}\b`) against the material name
3. **Fallback** — return `DEFAULT_MATERIAL_CODE` property value (default: `ms`)

```python
name_lower = material_name.lower().strip()

# Stage 1: Direct lookup
if name_lower in MATERIAL_TYPE_MAP:
    return MATERIAL_TYPE_MAP[name_lower]

# Stage 2: Word-boundary partial match
for key, code in MATERIAL_TYPE_MAP.items():
    if re.search(rf'\b{re.escape(key)}\b', name_lower):
        return code

# Stage 3: Fallback
return self.values["DEFAULT_MATERIAL_CODE"]
```

### Edge Cases

- The `\b` word boundary on numeric keys like `"304"` could match `"3040"` (unlikely but possible). Stage 1 exact match catches most cases first.
- Material names with special characters are sanitized when used as `na=` (commas → underscores, parentheses removed).

### Sanity Check

`get_sanity_checks()` emits a squawk when the material name is not recognized and falls back to the default code:

```
Material 'SomeMaterial' not recognized - using default material code 'ms'.
Recognized: ms (steel), ss (stainless), al (aluminium), cp (copper), br (brass)
```

## Plasma VarSet

### Overview

When operation-level values (StartDepth, FinalDepth) are 0 or unset, and tool-level values (diameter) are unavailable, the post-processor falls back to a document-level `App::VarSet` object.

### Identification

- Must be an `App::VarSet` document object
- Its `Label` property must be set to `"Plasma"` (internal `Name` can be anything)
- Must be a direct child of the document containing the Job (same level as the Job)

### Variables

All variables are plain floats:

| Variable | Purpose | Used For |
|----------|---------|----------|
| `PierceHeight` | Pierce height | Fallback for StartDepth |
| `CutHeight` | Cut height | Fallback for FinalDepth |
| `KerfWidth` | Kerf width | Fallback for tool diameter |
| `MaterialThickness` | Material thickness | Fallback for job stock thickness |

### Fallback Chain

Each value follows this precedence:

1. Operation property (`item.StartDepth` / `item.FinalDepth`)
2. Operation's Base property (`item.Base.StartDepth` / `item.Base.FinalDepth`)
3. Operation's proxy (`item.Proxy.StartDepth` / `item.Proxy.FinalDepth`)
4. Plasma VarSet variable
5. Hardcoded default

Values of 0 or negative are treated as "not set" and trigger the next fallback level.

### Implementation

`_get_plasma_varset_value()` searches `self._job.Document.Objects` for an object with `Label == "Plasma"` and `"VarSet" in obj.TypeId`:

```python
for obj in doc.Objects:
    if obj.Label == "Plasma" and "VarSet" in obj.TypeId:
        value = getattr(obj, name, None)
        if value is not None:
            return float(value)
return default
```

## Property Schemas

### Common Properties

`get_common_property_schema()` overrides base class common properties:

| Property | Default | Notes |
|----------|---------|-------|
| `file_extension` | `"ngc"` | LinuxCNC format |
| `supports_tool_radius_compensation` | `True` | |
| `preamble` | Built dynamically | See Preamble section |
| `postamble` | Built dynamically | See Postamble section |
| `safetyblock` | `""` | Empty string |

The method uses `copy.deepcopy(super().get_common_property_schema())` to avoid mutating shared state.

### Monokrom-Specific Properties

`get_property_schema()` returns a list of property dicts:

| Property | Type | Runtime | Default | Description |
|----------|------|---------|---------|-------------|
| `pierce_delay` | integer | True | 300 | Pierce delay ms (0–10000) |
| `default_thc` | bool | True | True | Default THC state |
| `include_na` | bool | — | False | Include material name |
| `include_mc` | bool | — | True | Include material type code |
| `default_material_code` | string | — | `ms` | Fallback material code |
| `output_line_numbers` | bool | True | False | Output Nxxxx line numbers |
| `suppress_z` | bool | True | True | Strip Z/F from moves |
| `suppress_z_exceptions` | string | True | — | Comma-separated op labels |
| `tool_change` | bool | True | False | Output Tx M6 commands |

### Runtime vs Persistent

Properties with `runtime: True` only appear on the post-process Overview tab and are written to `.postprocessor_properties` — they are not saved in the `.FCStd` file. Properties without `runtime` are persistent and saved in `PostProcessorPropertyOverrides` JSON.

## Preamble & Postamble

### Preamble (Built in `_expand_prefix`)

```
;
;begin pre-amble
G40 (cutter compensation: off)
G90 (distance mode: absolute)
M52 P1 (adaptive feed: on)
M65 P2 (enable THC)
M65 P3 (enable torch)
M68 E3 Q0 (velocity 100%)
G21 (units: metric)              ← or G20 for imperial
G64 P0.0254 Q0.025 (tracking tolerances: 0.0254mm)  ← or imperial equivalents
```

Commands:
- `G40` — Cutter compensation off
- `G90` — Absolute distance mode
- `M52 P1` — Adaptive feed rate on
- `M65 P2` — Enable THC (Torch Height Control)
- `M65 P3` — Enable torch
- `M68 E3 Q0` — Velocity 100%
- `G21`/`G20` — Metric/inch units
- `G64 P... Q...` — Path blending with tracking tolerances

### Postamble (Built in `_set_postamble`)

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

Commands:
- Same teardown G-codes as preamble
- `M5 $-1` — Backup stop
- `M159 P601 Q0` — Reset pierce mode to normal (Monokrom-specific)
- Statistics section — dynamically generated with pierce count and cut length
- `M30` — Program end

### Schema Defaults

The Monokrom post sets `preamble` and `postamble` to empty strings in the schema. The actual content is built dynamically in `_expand_prefix()` and `_set_postamble()` via string concatenation:

```python
self.values["PREAMBLE"] += "\n".join(preamble)
```

## Z-Axis Suppression

### Mechanism

`_is_z_suppressed()` checks if Z should be suppressed for an operation:

```python
if not self.values.get("SUPPRESS_Z", False):
    return False  # Never suppress if property is False

exceptions = {name.strip() for name in exceptions_str.split(",") if name.strip()}
op_label = getattr(operation, "Label", "") if operation else ""
return op_label not in exceptions  # Suppress unless in exceptions list
```

When suppressed, `_convert_move()` creates a copy of parameters without Z and F:

```python
params = {k: v for k, v in command.Parameters.items() if k not in ("Z", "F")}
```

### Blank Command Suppression

Bare `G0` and `G1` commands (with no parameters) are suppressed — they are artifacts of parameter stripping:

```python
if command.Name in ("G0", "G1") and not command.Parameters:
    return None
```

## Sanity Checks

`get_sanity_checks(job)` returns a list of squawks (warnings):

### Pierce Delay Check

Uses an amperage-aware formula derived from Monokrom process database analysis:

```
recommended_delay = max(
    PIERCE_DELAY_MIN_MS,                    # 200ms
    BASE_MS_PER_MM * thickness / ratio      # 70ms/mm adjusted by amperage
)
ratio = min(cut_amps, 200) / 60            # Capped at 200A, reference 60A
```

Higher amperage = shorter delay needed (inverse relationship). If CutAmps is unavailable, falls back to thickness-only: `70ms/mm * thickness`.

### Material Type Check

Emits a squawk when the material name is not recognized and falls back to the default code.

## Development Environment

### FreeCAD AppImage Wrapper

The project uses an extracted FreeCAD AppImage deployment at `~/freecad_env`:

- **Python interpreter:** `~/freecad_env/usr/bin/python` (Python 3.11)
- **Do NOT use system `python3`** — it runs Python 3.13 which cannot import FreeCAD modules
- FreeCAD/Path are C++ `.so` modules requiring full FreeCAD bootstrap

### Linting

```bash
# Ruff — syntax checking only, no FreeCAD env needed
ruff check
```

Config: `ruff.toml`
- `target-version = "py311"`
- `ignore = ["E402"]` (module level imports before sys.path manipulation)

### Type Checking

```bash
# ty — requires FreeCAD env configured via openCode.json LSP
ty
```

Config: `ty.toml`
- Ignores `unresolved-import` for FreeCAD/Path C++ modules (require full bootstrap)
- PYTHONPATH set in `openCode.json`:

```json
{
    "lsp": {
        "ty": {
            "env": {
                "PYTHONPATH": "$HOME/freecad_env/usr/lib:$HOME/freecad_env/usr/Mod:$HOME/freecad_env/usr/lib/python3.11:$HOME/freecad_env/usr/lib/python3.11/lib-dynload"
            }
        }
    }
}
```

## Testing

### Runner

```bash
# Run all tests
./Tests/run_tests.py

# Verbose
./Tests/run_tests.py -v

# Single file
./Tests/run_tests.py test_monokrom.py

# Coverage
pytest Tests/ --cov=monokrom_plasma_post
```

`Tests/run_tests.py` sets FreeCAD PYTHONPATH and delegates to pytest.

### Scope

- **Primary target:** `MonokromPlasma` post (`monokrom_plasma_post.py`)
- **Reference only:** Posts in `Samples/` are reference implementations, not test targets

### Test Matrix

| Category | File | Tests | What It Validates |
|----------|------|-------|-------------------|
| Core loading | `test_monokrom.py` | 12 | Factory resolution, `reinitialize()`, `export2()` returns sections |
| G-code content | `test_monokrom.py` | 12 | Magic comment params, HAL feed, torch commands, statistics |
| Property overrides | `test_monokrom.py` | 12 | JSON overrides via `PostProcessorPropertyOverrides` |
| Magic comment format | `test_magic_comment.py` | 11 | Param order, optional params (ca/mc/na), value formatting |
| Material mapping | `test_material_map.py` | 9 | All 19 entries, 5 codes, case variants, entry count |
| Edge cases | `test_edge_cases.py` | 15 | Arc statistics, sanity checks, suppress_z, torch control, multiple ops |
| Programmatic fixtures | `test_programmatic_fixtures.py` | 18 | Full circle arc length, partial arcs, G2/G3 direction, single pierce, multi-op stats |

**Total: 46 tests across 17 test classes in 5 test files**

### Fixture Strategy

#### Hand-crafted Fixtures

`.FCStd` files in `Tests/fixtures/hand_crafted/`:
- `test1_23_6.FCStd` — Standard test job
- `test1_23_6_Tx_M6.FCStd` — Tool change mode test job

Loaded via `load_job` fixture in `conftest.py`.

#### Programmatic Fixtures

`Tests/fixtures/programmatic.py` provides 6 builder functions:

| Function | Purpose |
|----------|---------|
| `build_job()` | Minimal Job with stock box, machine, postprocessor setup |
| `build_tool_controller()` | TC with Tool (diameter, feed rate) |
| `build_profile()` | Profile operation with pre-built Path |
| `build_full_circle_job()` | Single Profile with 360° arc (tests full circle length = 2πr) |
| `build_partial_arc_job()` | Partial arc (tests angle calculation) |
| `build_g2_g3_arcs_job()` | Mixed G2/G3 arcs (tests cross-product direction detection) |
| `build_single_pierce_no_cut_job()` | Pierce with no XY movement (tests pierce=1, cuts=0, length=0) |
| `build_single_z_plunge_job()` | Single Z plunge + cutting move (tests torch ignition on first Z) |
| `build_multi_arc_statistics_job()` | Two operations with arcs (tests stats totals across ops) |

#### Shared Fixtures

`Tests/conftest.py` provides:

| Fixture | Purpose |
|---------|---------|
| `close_documents` | Autouse fixture — closes all FreeCAD docs after each test |
| `load_job` | Loads hand-crafted FCStd fixture |
| `load_monokrom_post` | Loads and reinitializes MonokromPlasma post |
| `post_gcode` | Runs `export2()`, returns combined G-code string |
| `apply_override` | Applies JSON property overrides |
| `programmatic_monokrom_post` | Loads post for programmatic jobs |
| `programmatic_post_gcode` | Runs export2() on programmatic post |

### Assertion Helpers

| Function | Validates |
|----------|-----------|
| `assert_magic_comment(gcode, expected_params)` | Magic comment exists, params match |
| `assert_hal_feed(gcode)` | `F#<_hal[plasmac.cut-feed-rate]>` present |
| `assert_torch_commands(gcode)` | `M3` and `M5` present |
| `assert_statistics(gcode)` | Statistics section present |
| `assert_no_blank_moves(gcode)` | No bare `G0` or `G1` lines |
| `assert_gcode_no_magic_comment(gcode)` | No magic comment (for tool_change mode) |

### Assertion Rules

1. Never just check "file was produced" — validate G-code content
2. Magic comment params must match job/tool settings exactly
3. HAL feed references must be present
4. Torch commands: `M3 $0 S1` (start), `M5 $0` (stop)
5. Blank G0/G1 lines must not appear in output
6. Statistics section must have correct pierce count and cut length

### Gotchas for Test Writers

- All tests must run inside FreeCAD's environment
- FreeCAD objects must be garbage-collected properly (use `close_documents` autouse fixture)
- `export2()` returns `[(section_name, gcode_string), ...]` tuples
- Property overrides use JSON — test malformed JSON to verify error handling
- Arc length tests need precise geometry control — use programmatic fixtures
- The fixture Job (`test1_23_6.FCStd`) is a `Path::FeaturePython` without `Material` attribute — use `Stock.Material` for material name changes

## File/Directory Structure

### Top-Level

| File | Purpose |
|------|---------|
| `monokrom_plasma_post.py` | Main post-processor (~1028 lines, single class) |
| `README.md` | User-facing documentation |
| `AGENTS.md` | Developer/AI agent instructions |
| `DESIGN.md` | This file — technical design documentation |
| `ruff.toml` | Ruff linting configuration |
| `ty.toml` | Type checking configuration |
| `openCode.json` | LSP environment configuration |
| `review.md` | Code review notes and bug tracker |
| `testplan.md` | Test framework plan |

### Samples/

Reference implementations, not test targets:

| File | Purpose |
|------|---------|
| `generic_plasma_post.py` | Generic plasma/laser/waterjet post |
| `linuxcnc_post.py` | LinuxCNC 3-axis mill post |
| `LinuxCNC_Monokrom.scpost` | SheetCam Lua post (same magic-comment format) |
| `single_circle.ngc` | Sample G-code output |
| `hole_test_sketchbasic.ngc` | Sample G-code output |

### Tests/

| File | Purpose |
|------|---------|
| `run_tests.py` | Test runner — FreeCAD env setup + pytest entry point |
| `conftest.py` | Shared pytest fixtures and assertion helpers |
| `test_monokrom.py` | Core loading, G-code content, property overrides |
| `test_magic_comment.py` | Magic comment format validation |
| `test_material_map.py` | MATERIAL_TYPE_MAP dict lookups |
| `test_edge_cases.py` | Arcs, sanity checks, suppress_z, torch control |
| `test_programmatic_fixtures.py` | Geometry control: arc length, G2/G3, single pierce |
| `fixtures/hand_crafted/` | `.FCStd` fixture files |
| `fixtures/programmatic.py` | Programmatic job builder functions |

## Key Implementation Patterns

### Property Schema Pattern

Posts define `get_property_schema()` returning a list of dicts:

```python
{
    "name": "property_name",
    "type": "integer",          # bool, int, float, str, text, choice, file
    "runtime": True,            # Only on Overview tab, not saved to .FCStd
    "label": "Human Label",
    "default": 300,
    "min": 0,                   # For int/float
    "max": 10000,               # For int/float
    "help": "Description text",
}
```

Common properties (`preamble`, `postamble`, `safetyblock`, `file_extension`) are overridden in `get_common_property_schema()`.

### Transformation Pattern

Transformations are applied in `_expand_postprocessor_commands()` between post-processing stages. Each plasma post injects:

1. Magic comment (once per job)
2. Torch control (per operation, based on Z movement)
3. Statistics (pierce count, cut length)
4. Postamble (statistics section + M30)

### Tool Change Suppression

`_expand_tool_change()` strips M6/M06 commands when `TOOL_CHANGE` is empty:

```python
def strip_m6(section_name, item, section_state):
    if item.Path:
        new_commands = [
            c for c in item.Path.Commands if c.Name not in ("M6", "M06")
        ]
        if len(new_commands) != len(item.Path.Commands):
            item.Path = Path.Path(new_commands)
    return None, None

self._edit_item_list(postables, strip_m6)
```

### VarSet Lookup

`_get_plasma_varset_value()` searches document objects:

```python
for obj in doc.Objects:
    if obj.Label == "Plasma" and "VarSet" in obj.TypeId:
        value = getattr(obj, name, None)
        if value is not None:
            return float(value)
return default
```

## Known Limitations & Future Work

Based on [review.md](review.md):

### Missing Features (from SheetCam post)

| # | Feature | SheetCam | FreeCAD | Priority |
|---|---------|----------|---------|----------|
| 8a | `gp=` (gas pressure) | ✅ | ❌ | P3 |
| 8b | `cm=` (cut mode) | ✅ | ❌ | P3 |
| 8c | Marker tool (`M3 $1 S1`) | ✅ | ❌ | P2 |
| 8d | Spot drilling (`M3 $2 S1`) | ✅ | ❌ | P2 |
| 8h | Scribe statistics | ✅ | ❌ | P3 |
| 8f | Hole cutting params | ✅ | ❌ | P3 |
| 8g | `M190`/`M66` material selection | ✅ | ❌ | P3 |

### Code Quality

| # | Issue | Lines | Impact |
|---|-------|-------|--------|
| 9 | `_convert_spindle_command` silently drops non-annotated spindle commands | 782 | P3 |
| 10 | `get_common_property_schema` uses `deepcopy` but `linuxcnc_post.py` doesn't | 100 | P3 |
| 11 | Word boundary regex edge case on numeric keys | 808 | P3 |

### Infrastructure

- No CI/CD pipeline — manual testing only
- Debug logging left enabled (`DEBUG = True`) — intentional for development, should be configurable

### Marker/Spot Tool Implementation Approach

For future marker tool support (review.md #8c):

- **Detection:** Check `item.ToolController.Name` for marker identifier (e.g., contains "Marker", "Scribe")
- **Changes needed:**
  - `_inject_torch_control()` — use `$1` for marker operations
  - `_convert_spindle_command()` — return `M3 $1 S1` / `M5 $1`
  - `_calculate_statistics()` — track `_scribe_count` and `_scribe_length`
  - `_set_postamble()` — add scribe statistics
  - Property schema — add `MARKER_TOOL_NAME` property

For spot drilling (review.md #8d):

- **Detection:** Similar — check `ToolController.Name` for spot drill identifier
- **G-code output:** Rapid → `M3 $2 S1` → `G91` → tiny `G1 X0.000001` → `G90` → `M5 $2`

## License

LGPL-2.1-or-later (see individual file headers)
