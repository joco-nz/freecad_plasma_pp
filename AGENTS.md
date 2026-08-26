# plasma_pp — AGENTS.md

CNC plasma postprocessors for FreeCAD CAM and LinuxCNC/PlasmaC.

## What's here

| File                                             | Purpose                                                                                                                                                            |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `Samples/generic_plasma_post.py`                 | Generic plasma/laser/waterjet post — torch Z-control, pierce/cooling delays, mark-entry-only, rapid-feed dry run                                                   |
| `Samples/linuxcnc_post.py`                       | LinuxCNC 3-axis mill post — path blending (G61/G61.1/G64), rigid tapping (G33.1)                                                                                   |
| `monokrom_plasma_post.py`                        | Monokrom Plasma on LinuxCNC — magic comment `o=0,...`, HAL feed `F#<_hal[plasmac.cut-feed-rate]>`, torch `M3 $0 S1`/`M5 $0`, material type mapping, cut statistics |
| `Samples/LinuxCNC_Monokrom.scpost`               | SheetCam postprocessor (Lua) — generates same magic-comment format as `MonokromPlasma`                                                                             |
| `Samples/single_circle.ngc`, `Samples/hole_test_sketchbasic.ngc` | Sample G-code output                                                                                                                                               |

## Project Environment (FreeCAD AppImage Wrapper)

- The project utilises an extracted FreeCAD AppImage deployment environment at `~/freecad_env`
- The FreeCAD Python interpreter is at `~/freecad_env/usr/bin/python` (Python 3.11)
- To run Python scripts: `~/freecad_env/usr/bin/python your_script.py` or `~/freecad_env/AppRun python your_script.py`
- Do NOT use raw `python3` — it runs system Python (3.13) which cannot import FreeCAD modules
- Linting (ruff) runs on syntax only and does not need the FreeCAD environment
- Type checking (ty) needs the FreeCAD environment configured via `openCode.json` LSP env
- FreeCAD/Path are C++ `.so` modules — ty ignores `unresolved-import` since they require full FreeCAD bootstrap

## Role: CAM Post-Processor Tester

- Your target script is a freeCAD Path/CAM G-Code post-processor.
- Location path: `.local/share/FreeCAD/v26-3/Macro/monokrom_plasma_post.py`
- All changes are made on the local `monokrom_plasma_post.py` file then copied to the above locaiton path.

## Execution Rules

- Never try to test by running `python3 monokrom_plasma_post.py` directly. Post-Processors must be evaluated against a CAM Job serialisation stream.
- When verifying structure, use headless Python snippets executing inside FreeCAD's environment to trigger the PathPost engine.
- The FreeCAD environment sets `PYTHONHOME`, `LD_LIBRARY_PATH`, and `QT_QPA_PLATFORM` automatically via `AppRun`.

## Testing Strategy

### Scope

- **Primary target:** `MonokromPlasma` post (`monokrom_plasma_post.py`)
- **Reference only:** Posts in `Samples/` are reference implementations, not test targets

### Framework

- **pytest** for structured test discovery, fixtures, parametrization
- **Runner:** `./Tests/run_tests.py` (sets FreeCAD PYTHONPATH, delegates to pytest)
- **Also runnable:** `pytest Tests/` if PYTHONPATH is pre-configured

### Test Categories

| Category | File | What it validates |
|----------|------|-------------------|
| Core loading | `test_monokrom.py` | PostProcessorFactory resolution, `reinitialize()`, `export2()` returns sections |
| G-code content | `test_monokrom.py` | Magic comment params, HAL feed, torch commands, statistics |
| Property overrides | `test_monokrom.py` | JSON overrides via `PostProcessorPropertyOverrides` |
| Magic comment format | `test_magic_comment.py` | Param order, optional params (ca, mc, na), valid ranges |
| Material mapping | `test_material_map.py` | MATERIAL_TYPE_MAP dict: all 19 entries, 5 codes, case variants |
| Edge cases | `test_edge_cases.py` | Arc statistics, sanity checks, suppress_z, torch control, multiple ops |
| Programmatic | `test_programmatic_fixtures.py` | Full circle arc length, partial arcs, G2/G3 direction, single pierce, multi-op stats |

### Fixture Strategy

- **Hand-crafted `.FCStd` files** in `Tests/fixtures/hand_crafted/` — existing test jobs for real-world scenarios
- **Programmatic fixtures** in `Tests/fixtures/programmatic.py` + `conftest.py` — build minimal jobs via FreeCAD API with pre-built Path.Command objects for precise geometry control (arc length, G2/G3 direction, single pierce)

### Assertion Rules

- **Never** just check "file was produced" — validate G-code content
- Magic comment params must match job/tool settings exactly
- HAL feed references must be present: `F#<_hal[plasmac.cut-feed-rate]>`
- Torch commands: `M3 $0 S1` (start), `M5 $0` (stop)
- Blank G0/G1 lines must not appear in output
- Statistics section must be present with correct pierce count and cut length

### Execution

```bash
# Run all tests
./Tests/run_tests.py

# Run a specific test
pytest Tests/test_monokrom.py -v

# Run with coverage
pytest Tests/ --cov=monokrom_plasma_post
```

### Gotchas for Test Writers

- All tests must run inside FreeCAD's environment — use the shebang or PYTHONPATH setup
- FreeCAD objects must be garbage-collected properly between tests (close documents via `App.closeDocument()`)
- `export2()` returns a list of `(section_name, gcode_string)` tuples
- Property overrides use JSON — test malformed JSON to verify error handling
- Arc length tests need precise geometry control — use programmatic fixtures
- The fixture Job (`test1_23_6.FCStd`) is a `Path::FeaturePython` without `Material` attribute — use `Stock.Material` for material name changes

### Current Test Results

- **46 tests** across **17 test classes** in **5 test files**
- All passing with both `./Tests/run_tests.py` and the legacy `./Tests/test_post.py` smoke test

## Architecture

All Python posts inherit from `Path.Post.Processor.PostProcessor` (FreeCAD's CAM Path workbench). They are **not standalone scripts** — they are loaded by FreeCAD. Do not try to `python generic_plasma_post.py` directly; it will fail on `import FreeCAD`, `import Path`, etc.

Each post is a single class:

- `GenericPlasma` → aliased as `Generic_Plasma`, `Genericplasma`
- `Linuxcnc` → no alias
- `MonokromPlasma` → aliased as `Monokrom_Plasma`, `Monokromplasma`

The `PostProcessorFactory` discovers posts by title-casing the class name.

## Key patterns

### Property schemas

Posts define `get_property_schema()` returning a list of dicts with `name`, `type`, `default`, `label`, `help`. Common properties (`preamble`, `postamble`, `safetyblock`, `file_extension`) are overridden in `get_common_property_schema()`.

### Transformations

Posts modify postables via `_expand_postprocessor_commands()` (called between Stage 1 ordering and Stage 2 expansion). Each plasma post injects torch control, delays, and other plasma-specific G-code into the command stream.

### Sanity checks

`get_sanity_checks(job)` returns squawks (warnings/notes/cautions) based on material thickness, feed rates, pierce delay, etc. The test squawk on `Samples/generic_plasma_post.py:495` is a known FIXME — remove it.

### Monokrom magic comment

Format: `(o=0,kw=...,ph=...,pd=...,ch=...,fr=...,mt=...,th=...,cv=...,pe=...,jh=...,jd=0[,ca=...,mc=...,na=...])`

- `kw` = kerf width, `ph` = pierce height, `pd` = pierce delay (sec), `ch` = cut height, `fr` = feed rate, `mt` = material thickness, `th` = THC on/off, `cv` = cut volts, `pe` = end delay, `jh` = puddle jump height, `jd` = puddle jump delay, `ca` = cut amps (optional), `mc` = material type code (optional), `na` = material name (optional)

### Material type mapping

`MATERIAL_TYPE_MAP` in `monokrom_plasma_post.py` maps FreeCAD material names to codes: `ms` (steel), `ss` (stainless), `al` (aluminium), `cp` (copper), `br` (brass). Lookup is case-insensitive exact match, then partial match, then fallback to `default_material_code`.

## Gotchas

- These are FreeCAD plugin files. The only user-facing documentation is in each file's docstring and the `tooltip` property. See `README.md` for usage.
- **Parameter order matters.** LinuxCNC doesn't want `K` on XY-plane arcs. `PARAMETER_ORDER` is `"XYZABCIJFSTQRLHDP"` in LinuxCNC and Monokrom posts, and a list in GenericPlasma.
- **Monokrom preamble/postamble are empty strings** by default — the post builds them in `_expand_prefix()` and `_set_postamble()` instead of using the schema defaults.
- **Arc length calculation** in `_calculate_statistics()` handles full circles vs partial arcs using cross-product sign for G2/G3 direction. This is non-trivial geometry.
- **SheetCam post** (`Samples/LinuxCNC_Monokrom.scpost`) and **FreeCAD Monokrom post** (`monokrom_plasma_post.py`) produce the same magic-comment format but are independently maintained. Changes to the format should be applied to both.
- **Blank G0 and G1** with no parameters can appear. These lines should not get written to the output gcode files.
