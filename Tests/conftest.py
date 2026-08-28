"""Shared pytest fixtures for FreeCAD environment and test helpers."""
import json
import os
import sys
import pytest

# FreeCAD env setup (must come before FreeCAD imports)
FC_ENV = os.path.expanduser("~/freecad_env")
sys_path = (
    os.path.join(FC_ENV, "usr", "Mod"),
    os.path.join(FC_ENV, "usr", "lib"),
    os.path.join(FC_ENV, "usr", "lib", "python3.11"),
    os.path.join(FC_ENV, "usr", "lib", "python3.11", "lib-dynload"),
)
for p in sys_path:
    if p not in __import__("sys").path:
        __import__("sys").path.insert(0, p)

# Add Tests directory to path for importing fixtures
_tests_dir = os.path.dirname(os.path.abspath(__file__))
if _tests_dir not in sys.path:
    sys.path.insert(0, _tests_dir)

import FreeCAD as App
import Path  # noqa: F401  # Required for FreeCAD Path workbench bootstrap
from Path.Post.Processor import PostProcessorFactory


@pytest.fixture(autouse=True)
def close_documents():
    """Close all FreeCAD documents after each test to avoid state leakage."""
    yield
    for doc_name in list(App.listDocuments()):
        App.closeDocument(doc_name)


@pytest.fixture
def fcstd_fixture_path():
    """Return the path to the hand-crafted fixtures directory."""
    test_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(test_dir, "fixtures", "hand_crafted")


@pytest.fixture
def load_job(fcstd_fixture_path, request):
    """Load a hand-crafted FCStd fixture and return the Job object.

    Usage:
        job = load_job("test1_23_6.FCStd")
    """
    fixture_name = request.param if hasattr(request, "param") else "test1_23_6.FCStd"
    path = os.path.join(fcstd_fixture_path, fixture_name)
    assert os.path.exists(path), f"Fixture missing: {path}"
    doc = App.openDocument(path)
    job = doc.getObject("Job")
    assert job is not None, f"Could not locate 'Job' object in {fixture_name}"
    return job


@pytest.fixture
def load_monokrom_post(load_job):
    """Load and reinitialize the MonokromPlasma post for a given job."""
    post = PostProcessorFactory.get_post_processor(load_job, "monokrom_plasma")
    assert post is not None, "Could not load monokrom_plasma post processor"
    assert not hasattr(post, "Error"), f"Post load error: {post.Error}"
    post.reinitialize()
    load_job.PostProcessorArgs = "--no-show-editor"
    return post


@pytest.fixture
def post_gcode(load_monokrom_post):
    """Run export2() on the post and return the combined G-code string."""
    sections = load_monokrom_post.export2()
    assert sections is not None, "export2() returned None"
    gcode = ""
    for section_name, gcode_text in sections:
        gcode += gcode_text + "\n"
    return gcode


@pytest.fixture
def apply_override(load_job, request):
    """Apply property overrides to a job and return the post.

    Usage:
        post = apply_override({"tool_change": True})
    """
    overrides = request.param if hasattr(request, "param") else {}
    if overrides:
        load_job.PostProcessorPropertyOverrides = json.dumps(overrides)
    post = PostProcessorFactory.get_post_processor(load_job, "monokrom_plasma")
    assert post is not None, "Could not load monokrom_plasma post processor"
    assert not hasattr(post, "Error")
    post.reinitialize()
    load_job.PostProcessorArgs = "--no-show-editor"
    return post


@pytest.fixture
def full_circle_arc_job():
    """Job with a single Profile containing a full 360-degree circle arc.

    Generates a G3 arc that completes a full circle, testing:
    - Arc length calculation for full circles
    - Statistics: 1 pierce, 1 cut, length = 2*pi*r
    """
    from fixtures.programmatic import build_full_circle_job

    doc = App.newDocument("FullCircleTest")
    job, profile, tc, tool = build_full_circle_job(doc, "FullCircle", radius=10.0)
    job.PostProcessorArgs = "--no-show-editor"
    return job, profile, tc, tool


@pytest.fixture
def partial_arc_job():
    """Job with a single Profile containing a partial arc (< 360 degrees).

    Generates a G3 arc covering 270 degrees, testing:
    - Arc length calculation for partial arcs
    - Statistics: 1 pierce, 1 cut, length = (angle/360) * 2*pi*r
    """
    from fixtures.programmatic import build_partial_arc_job

    doc = App.newDocument("PartialArcTest")
    job, profile, tc, tool = build_partial_arc_job(
        doc, "PartialArc", radius=10.0, start_angle=0.0, end_angle=270.0
    )
    job.PostProcessorArgs = "--no-show-editor"
    return job, profile, tc, tool


@pytest.fixture
def g2_g3_arcs_job():
    """Job with operations containing both G2 (CW) and G3 (CCW) arcs.

    Tests the cross-product sign detection for arc direction.
    """
    from fixtures.programmatic import build_g2_g3_arcs_job

    doc = App.newDocument("G2G3ArcsTest")
    job, profile, tc, tool = build_g2_g3_arcs_job(doc, "G2G3Arcs", radius=10.0)
    job.PostProcessorArgs = "--no-show-editor"
    return job, profile, tc, tool


@pytest.fixture
def single_pierce_no_cut_job():
    """Job with a Profile that has a pierce (G1 Z move) but no cutting moves.

    Tests: pierce count = 1, cut count = 0, length = 0
    """
    from fixtures.programmatic import build_single_pierce_no_cut_job

    doc = App.newDocument("SinglePierceTest")
    job, profile, tc, tool = build_single_pierce_no_cut_job(doc, "SinglePierce")
    job.PostProcessorArgs = "--no-show-editor"
    return job, profile, tc, tool


@pytest.fixture
def multi_arc_statistics_job():
    """Job with multiple operations, each containing arcs.

    Tests: statistics totals across operations, separate magic comments.
    """
    from fixtures.programmatic import build_multi_arc_statistics_job

    doc = App.newDocument("MultiArcStatsTest")
    job, profiles, tc, tool = build_multi_arc_statistics_job(doc, "MultiArcStats")
    job.PostProcessorArgs = "--no-show-editor"
    return job, profiles, tc, tool


@pytest.fixture
def imperial_post_gcode(load_job):
    """Run export2() with OUTPUT_UNITS set to imperial."""
    from Machine.models.machine import OutputUnits
    from Path.Post.Processor import PostProcessorFactory

    # Override the job's property overrides to include imperial units
    import json
    overrides = json.loads(load_job.PostProcessorPropertyOverrides or "{}")
    overrides["suppress_z"] = False
    load_job.PostProcessorPropertyOverrides = json.dumps(overrides)

    post = PostProcessorFactory.get_post_processor(load_job, "monokrom_plasma")
    assert post is not None
    assert not hasattr(post, "Error")

    # Override units before reinitialize so init_values picks them up
    post._units = "Imperial"
    post.values["OUTPUT_UNITS"] = OutputUnits.IMPERIAL
    post.values["UNITS_PER_MM"] = 25.4
    post.values["PRECISION"] = 4

    post.reinitialize()
    load_job.PostProcessorArgs = "--no-show-editor"
    sections = post.export2()
    gcode = "\n".join(text for _, text in sections)
    return gcode


@pytest.fixture
def single_z_plunge_job():
    """Job with a single Z plunge and one cutting move.

    Tests torch ignition on the first Z move (bug where _last_z was None).
    """
    from fixtures.programmatic import build_single_z_plunge_job

    doc = App.newDocument("SingleZPlungeTest")
    job, profile, tc, tool = build_single_z_plunge_job(doc, "SingleZPlunge")
    job.PostProcessorArgs = "--no-show-editor"
    return job, profile, tc, tool


@pytest.fixture
def programmatic_monokrom_post(full_circle_arc_job):
    """Load and reinitialize the MonokromPlasma post for a programmatic job."""
    job, profile, tc, tool = full_circle_arc_job
    post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
    assert post is not None, "Could not load monokrom_plasma post processor"
    assert not hasattr(post, "Error"), f"Post load error: {post.Error}"
    post.reinitialize()
    job.PostProcessorArgs = "--no-show-editor"
    return post


@pytest.fixture
def programmatic_post_gcode(programmatic_monokrom_post):
    """Run export2() on the programmatic post and return the combined G-code string."""
    sections = programmatic_monokrom_post.export2()
    assert sections is not None, "export2() returned None"
    gcode = ""
    for section_name, gcode_text in sections:
        gcode += gcode_text + "\n"
    return gcode


def assert_magic_comment(gcode, expected_params=None):
    """Assert that a magic comment (o=0,...) exists in the G-code.

    Args:
        gcode: The G-code string to check.
        expected_params: Optional dict of param=value pairs that must be present.

    Returns:
        The magic comment string if found, None otherwise.
    """
    import re

    match = re.search(r"\(o=0[^\)]*\)", gcode)
    assert match is not None, "No magic comment (o=0,...) found in G-code"
    comment = match.group(0)

    if expected_params:
        for key, value in expected_params.items():
            pattern = rf"{key}=([^,\)]+)"
            param_match = re.search(pattern, comment)
            assert param_match is not None, f"Parameter {key}= not found in magic comment"
            actual = param_match.group(1)
            # Unwrap pytest.approx objects
            if hasattr(value, "expected"):
                assert float(actual) == pytest.approx(value.expected, rel=1e-3), (
                    f"Magic comment {key}= {actual} != expected {value.expected}"
                )
            elif isinstance(value, float):
                assert float(actual) == pytest.approx(value, rel=1e-3), (
                    f"Magic comment {key}= {actual} != expected {value}"
                )
            else:
                assert actual == str(value), (
                    f"Magic comment {key}= '{actual}' != expected '{value}'"
                )

    return comment


def assert_hal_feed(gcode):
    """Assert that the HAL feed reference is present in the G-code."""
    assert "F#<_hal[plasmac.cut-feed-rate]>" in gcode, (
        "HAL feed reference F#<_hal[plasmac.cut-feed-rate]> not found"
    )


def assert_torch_commands(gcode):
    """Assert that torch ignition and extinguishment commands are present."""
    assert "M3" in gcode, "Torch ignite (M3) command not found"
    assert "M5" in gcode, "Torch extinguish (M5) command not found"


def assert_statistics(gcode):
    """Assert that a statistics section is present in the G-code."""
    assert "Pierces" in gcode or "statistics" in gcode.lower(), (
        "Statistics section not found in G-code"
    )


def assert_no_blank_moves(gcode):
    """Assert that bare G0 and G1 lines (with no parameters) are not in the output."""
    lines = gcode.split("\n")
    for line in lines:
        stripped = line.strip()
        if stripped in ("G0", "G1"):
            raise AssertionError(f"Blank {stripped} line in G-code output: {stripped!r}")


def assert_gcode_no_magic_comment(gcode):
    """Assert that no magic comment is present (for tool_change=True mode)."""
    import re

    match = re.search(r"\(o=0[^\)]*\)", gcode)
    assert match is None, (
        f"Magic comment found in G-code when tool_change is enabled: {match.group(0)}"
    )
