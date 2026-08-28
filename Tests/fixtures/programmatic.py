"""Programmatic fixture builders for FreeCAD Path jobs.

Builds minimal jobs via the FreeCAD API for edge case tests that require
precise geometry control (arc length, G2/G3 direction, single pierce, etc.).

Uses pre-built Path.Command objects instead of full feature trees (Sketch → Pad → Profile).
"""
import json
import math

import FreeCAD as App
import Part
import Path
from Path.Main import Job as JobModule
from Path.Main.Job import PathToolController
from Path.Op.Profile import Create as ProfileCreate


def build_tool_controller(doc, name="TC: 1.4mm Plasma", diameter=1.4,
                          horiz_feed=15.0):
    """Create a ToolController with a Tool.

    Args:
        doc: FreeCAD document
        name: TC name
        diameter: tool diameter (kerf)
        horiz_feed: feed rate in mm/s

    Returns:
        (tc, tool) tuple
    """
    tc = PathToolController.Create(name, toolNumber=1)
    tc.HorizFeed = horiz_feed

    tool = tc.Tool
    tool.Diameter = diameter

    return tc, tool


def build_profile(doc, name, commands, parent_job, tool_controller,
                  final_depth=10.0, start_depth=10.0):
    """Create a Profile operation with a pre-built Path.

    Args:
        doc: FreeCAD document
        name: Profile name
        commands: list of Path.Command objects
        parent_job: the Job to add this to
        tool_controller: the ToolController to assign
        final_depth: cut height
        start_depth: pierce height

    Returns:
        Profile FeaturePython object
    """
    profile = ProfileCreate(name, parentJob=parent_job)
    profile.ToolController = tool_controller
    profile.FinalDepth = final_depth
    profile.StartDepth = start_depth
    profile.Path = Path.Path(commands)
    return profile


def build_job(doc, name="TestJob", overrides=None):
    """Create a minimal Job with stock box, machine, and postprocessor setup.

    Args:
        doc: FreeCAD document
        name: Job name
        overrides: dict of postprocessor property overrides

    Returns:
        (job, tc, tool) tuple
    """
    box = Part.makeBox(100, 100, 10)
    doc.addObject("Part::Box", "Base")
    doc.Base.Shape = box
    doc.recompute()

    job = JobModule.Create(name, [doc.Base])
    job.Machine = "Origarmi Plasma"

    if overrides is not None:
        job.PostProcessorPropertyOverrides = json.dumps(overrides)

    tc, tool = build_tool_controller(doc)
    return job, tc, tool


def make_arc_command(g_code, x=None, y=None, i=None, j=None, k=None, f=None):
    """Helper to build G2/G3 arc commands with proper formatting.

    Args:
        g_code: 'G2' or 'G3'
        x, y: target coordinates
        i, j: arc center offsets
        k: arc height (optional)
        f: feed rate (optional)

    Returns:
        Path.Command object
    """
    parts = [g_code]
    if f is not None:
        parts.append(f"F{f:.3f}")
    if i is not None:
        parts.append(f"I{i:.6f}")
    if j is not None:
        parts.append(f"J{j:.6f}")
    if k is not None:
        parts.append(f"K{k:.6f}")
    if x is not None:
        parts.append(f"X{x:.6f}")
    if y is not None:
        parts.append(f"Y{y:.6f}")
    return Path.Command(" ".join(parts))


def make_rapid_command(x=None, y=None, z=None):
    """Helper to build G0 rapid move commands.

    Args:
        x, y, z: coordinates (optional)

    Returns:
        Path.Command object
    """
    parts = ["G0"]
    if x is not None:
        parts.append(f"X{x:.6f}")
    if y is not None:
        parts.append(f"Y{y:.6f}")
    if z is not None:
        parts.append(f"Z{z:.6f}")
    return Path.Command(" ".join(parts))


def make_linear_command(x=None, y=None, z=None, f=None):
    """Helper to build G1 linear move commands.

    Args:
        x, y, z: coordinates (optional)
        f: feed rate (optional)

    Returns:
        Path.Command object
    """
    parts = ["G1"]
    if f is not None:
        parts.append(f"F{f:.3f}")
    if x is not None:
        parts.append(f"X{x:.6f}")
    if y is not None:
        parts.append(f"Y{y:.6f}")
    if z is not None:
        parts.append(f"Z{z:.6f}")
    return Path.Command(" ".join(parts))


def make_comment_command(text):
    """Helper to build a comment command.

    Args:
        text: comment text

    Returns:
        Path.Command object
    """
    return Path.Command(f"({text})")


def make_end_command():
    """Helper to build a G0 F0 end-of-move command.

    Returns:
        Path.Command object
    """
    return Path.Command("G0 F0")


def build_full_circle_job(doc, name="FullCircle", radius=10.0,
                          pierce_height=10.0, cut_height=10.0,
                          feed_rate=15.0, tool_diameter=1.4,
                          overrides=None):
    """Build a job with a single Profile containing a full 360-degree circle arc.

    The arc starts at (radius, 0), goes CCW via G3 with center at (0,0),
    and returns to (radius, 0). This tests full circle arc length calculation.

    Args:
        doc: FreeCAD document
        name: Job name
        radius: circle radius
        pierce_height: Z height for pierce
        cut_height: Z height for cut
        feed_rate: feed rate in mm/s
        tool_diameter: tool diameter (kerf)
        overrides: postprocessor property overrides (merged with defaults)

    Returns:
        (job, profile, tc, tool) tuple
    """
    defaults = {"tool_change": False, "suppress_z": True}
    if overrides:
        defaults.update(overrides)
    job, tc, tool = build_job(doc, name, defaults)

    cmds = [
        make_comment_command("Full Circle"),
        make_rapid_command(z=15.0),
        make_rapid_command(x=radius, y=0.0),
        make_linear_command(f=16.667, z=pierce_height),
        make_arc_command("G3", x=radius, y=0.0, i=-radius, j=0.0, f=feed_rate),
        make_rapid_command(z=15.0),
        make_end_command(),
    ]

    profile = build_profile(doc, "Circle", cmds, job, tc,
                            final_depth=cut_height, start_depth=pierce_height)
    job.Operations.Group = [profile]

    return job, profile, tc, tool


def build_partial_arc_job(doc, name="PartialArc", radius=10.0,
                          start_angle=0.0, end_angle=90.0,
                          pierce_height=10.0, cut_height=10.0,
                          feed_rate=15.0, tool_diameter=1.4,
                          overrides=None):
    """Build a job with a single Profile containing a partial arc.

    The arc starts at start_angle, goes CCW via G3 to end_angle,
    with center at (0,0). This tests partial arc length calculation.

    Args:
        doc: FreeCAD document
        name: Job name
        radius: circle radius
        start_angle: start angle in degrees
        end_angle: end angle in degrees
        pierce_height: Z height for pierce
        cut_height: Z height for cut
        feed_rate: feed rate in mm/s
        tool_diameter: tool diameter (kerf)
        overrides: postprocessor property overrides

    Returns:
        (job, profile, tc, tool) tuple
    """
    defaults = {"tool_change": False, "suppress_z": True}
    if overrides:
        defaults.update(overrides)
    job, tc, tool = build_job(doc, name, defaults)

    start_rad = math.radians(start_angle)
    end_rad = math.radians(end_angle)

    sx = radius * math.cos(start_rad)
    sy = radius * math.sin(start_rad)
    ex = radius * math.cos(end_rad)
    ey = radius * math.sin(end_rad)

    cmds = [
        make_comment_command(f"Partial Arc {start_angle:.0f}-{end_angle:.0f}"),
        make_rapid_command(z=15.0),
        make_rapid_command(x=sx, y=sy),
        make_linear_command(f=16.667, z=pierce_height),
        make_linear_command(x=sx, y=sy, f=feed_rate),
        make_arc_command("G3", x=ex, y=ey, i=-sx, j=-sy, f=feed_rate),
        make_rapid_command(z=15.0),
        make_end_command(),
    ]

    profile = build_profile(doc, "PartialArc", cmds, job, tc,
                            final_depth=cut_height, start_depth=pierce_height)
    job.Operations.Group = [profile]

    return job, profile, tc, tool


def build_g2_g3_arcs_job(doc, name="G2G3Arcs", radius=10.0,
                         pierce_height=10.0, cut_height=10.0,
                         feed_rate=15.0, tool_diameter=1.4,
                         overrides=None):
    """Build a job with a single Profile containing both G2 (CW) and G3 (CCW) arcs.

    Creates a shape with a G3 quarter arc followed by a G2 quarter arc,
    testing the cross-product sign detection for arc direction.

    Args:
        doc: FreeCAD document
        name: Job name
        radius: circle radius
        pierce_height: Z height for pierce
        cut_height: Z height for cut
        feed_rate: feed rate in mm/s
        tool_diameter: tool diameter (kerf)
        overrides: postprocessor property overrides

    Returns:
        (job, profile, tc, tool) tuple
    """
    defaults = {"tool_change": False, "suppress_z": True}
    if overrides:
        defaults.update(overrides)
    job, tc, tool = build_job(doc, name, defaults)

    cmds = [
        make_comment_command("G2 and G3 Arcs"),
        make_rapid_command(z=15.0),
        make_rapid_command(x=radius, y=0.0),
        make_linear_command(f=16.667, z=pierce_height),
        make_linear_command(x=radius, y=radius, f=feed_rate),
        make_arc_command("G3", x=0.0, y=radius, i=-radius, j=0.0, f=feed_rate),
        make_linear_command(x=-radius, y=radius, f=feed_rate),
        make_arc_command("G2", x=-radius, y=0.0, i=0.0, j=radius, f=feed_rate),
        make_linear_command(x=-radius, y=-radius, f=feed_rate),
        make_arc_command("G3", x=0.0, y=-radius, i=-radius, j=0.0, f=feed_rate),
        make_linear_command(x=radius, y=-radius, f=feed_rate),
        make_arc_command("G2", x=radius, y=0.0, i=0.0, j=-radius, f=feed_rate),
        make_rapid_command(z=15.0),
        make_end_command(),
    ]

    profile = build_profile(doc, "MixedArcs", cmds, job, tc,
                            final_depth=cut_height, start_depth=pierce_height)
    job.Operations.Group = [profile]

    return job, profile, tc, tool


def build_single_pierce_no_cut_job(doc, name="SinglePierceNoCut",
                                   pierce_height=10.0,
                                   feed_rate=15.0, tool_diameter=1.4,
                                   overrides=None):
    """Build a job with a Profile that has a pierce but no cutting moves.

    Creates a G1 Z plunge (pierce) at a single location with no XY movement,
    testing: pierce count = 1, cut count = 0, length = 0.

    Args:
        doc: FreeCAD document
        name: Job name
        pierce_height: Z height for pierce
        feed_rate: feed rate in mm/s
        tool_diameter: tool diameter (kerf)
        overrides: postprocessor property overrides

    Returns:
        (job, profile, tc, tool) tuple
    """
    defaults = {"tool_change": False, "suppress_z": True}
    if overrides:
        defaults.update(overrides)
    job, tc, tool = build_job(doc, name, defaults)

    cmds = [
        make_comment_command("Single Pierce No Cut"),
        make_rapid_command(z=15.0),
        make_rapid_command(x=0.0, y=0.0),
        make_linear_command(f=16.667, z=pierce_height),
        make_rapid_command(z=15.0),
        make_end_command(),
    ]

    profile = build_profile(doc, "SinglePierce", cmds, job, tc,
                            final_depth=pierce_height, start_depth=pierce_height)
    job.Operations.Group = [profile]

    return job, profile, tc, tool


def build_single_z_plunge_job(doc, name="SingleZPlunge",
                               pierce_height=10.0, cut_height=10.0,
                               feed_rate=15.0, tool_diameter=1.4,
                               overrides=None):
    """Build a job with a single Z plunge and one cutting move.

    Tests torch ignition on the first Z move (the bug where _last_z was None).

    Args:
        doc: FreeCAD document
        name: Job name
        pierce_height: Z height for pierse
        cut_height: Z height for cut
        feed_rate: feed rate in mm/s
        tool_diameter: tool diameter (kerf)
        overrides: postprocessor property overrides

    Returns:
        (job, profile, tc, tool) tuple
    """
    defaults = {"tool_change": False, "suppress_z": False}
    if overrides:
        defaults.update(overrides)
    job, tc, tool = build_job(doc, name, defaults)

    cmds = [
        make_comment_command("Single Z Plunge Torch Test"),
        make_rapid_command(z=15.0),
        make_rapid_command(x=0.0, y=0.0),
        make_linear_command(f=16.667, z=pierce_height),
        make_linear_command(x=50.0, z=cut_height, f=feed_rate),
        make_rapid_command(z=15.0),
        make_end_command(),
    ]

    profile = build_profile(doc, "SingleZPlunge", cmds, job, tc,
                            final_depth=cut_height, start_depth=pierce_height)
    job.Operations.Group = [profile]

    return job, profile, tc, tool


def build_multi_arc_statistics_job(doc, name="MultiArcStats",
                                   pierce_height=10.0, cut_height=10.0,
                                   feed_rate=15.0, tool_diameter=1.4,
                                   overrides=None):
    """Build a job with multiple operations, each containing arcs.

    Creates two Profile operations (ArcOp1 and ArcOp2), each with a full
    circle arc, testing: statistics totals across operations, separate magic comments.

    Args:
        doc: FreeCAD document
        name: Job name
        pierce_height: Z height for pierce
        cut_height: Z height for cut
        feed_rate: feed rate in mm/s
        tool_diameter: tool diameter (kerf)
        overrides: postprocessor property overrides

    Returns:
        (job, profiles, tc, tool) tuple
    """
    defaults = {"tool_change": False, "suppress_z": True}
    if overrides:
        defaults.update(overrides)
    job, tc, tool = build_job(doc, name, defaults)

    profiles = []

    for i, (label, cx, cy, r) in enumerate([
        ("ArcOp1", 0.0, 0.0, 10.0),
        ("ArcOp2", 25.0, 0.0, 5.0),
    ]):
        cmds = [
            make_comment_command(f"{label}"),
            make_rapid_command(z=15.0),
            make_rapid_command(x=cx + r, y=cy),
            make_linear_command(f=16.667, z=pierce_height),
            make_linear_command(x=cx + r, y=cy + r, f=feed_rate),
            make_arc_command("G3", x=cx + r, y=cy, i=-r, j=0.0, f=feed_rate),
            make_rapid_command(z=15.0),
            make_end_command(),
        ]

        profile = build_profile(doc, label, cmds, job, tc,
                                final_depth=cut_height, start_depth=pierce_height)
        profiles.append(profile)

    job.Operations.Group = profiles

    return job, profiles, tc, tool
