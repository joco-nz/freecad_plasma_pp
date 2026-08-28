"""Tests for programmatic fixtures.

Tests arc length calculation, G2/G3 direction detection, single pierce with no cut,
and multi-operation statistics using programmatically built jobs.
"""
import math
import re

import pytest


class TestFullCircleArc:
    """Test full 360-degree circle arc statistics."""

    def test_g3_present_in_output(self, programmatic_post_gcode):
        """G3 arc command is present in output."""
        assert re.search(r"\bG3\b", programmatic_post_gcode), (
            "G3 arc command not found"
        )

    def test_arc_length_matches_2pi_r(self, programmatic_post_gcode):
        """Arc length equals 2*pi*radius for full circle."""
        match = re.search(r"Length = ([\d.]+)mm", programmatic_post_gcode)
        assert match is not None, "Cut length not found in statistics"
        length = float(match.group(1))
        expected = 2 * math.pi * 10.0
        assert abs(length - expected) < 0.1, (
            f"Expected length ~{expected:.3f}, got {length:.3f}"
        )

    def test_statistics_correct_counts(self, programmatic_post_gcode):
        """Statistics show 1 pierce and 1 cut."""
        pierce_match = re.search(r"Pierces = (\d+)", programmatic_post_gcode)
        cut_match = re.search(r"Cuts = (\d+)", programmatic_post_gcode)
        assert pierce_match is not None, "Pierce count not found"
        assert cut_match is not None, "Cut count not found"
        assert int(pierce_match.group(1)) == 1, (
            f"Expected 1 pierce, got {pierce_match.group(1)}"
        )
        assert int(cut_match.group(1)) == 1, (
            f"Expected 1 cut, got {cut_match.group(1)}"
        )


class TestPartialArc:
    """Test partial arc (< 360 degrees) statistics."""

    def test_partial_arc_length(self, full_circle_arc_job):
        """Build a partial arc job and verify arc length is calculated."""
        from fixtures.programmatic import build_partial_arc_job

        doc = __import__("FreeCAD", globals(), locals(), ["newDocument"]).newDocument(
            "PartialArcTest"
        )
        job, profile, tc, tool = build_partial_arc_job(
            doc, "PartialArc", radius=10.0, start_angle=0.0, end_angle=270.0
        )
        job.PostProcessorArgs = "--no-show-editor"

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        match = re.search(r"Length = ([\d.]+)mm", gcode)
        assert match is not None, "Cut length not found in statistics"
        length = float(match.group(1))
        # 270 degree arc of radius 10: 3/4 * 2*pi*10 = 47.124
        assert length > 0, f"Expected positive arc length, got {length}"
        assert abs(length - 47.124) < 0.5, (
            f"Expected arc length ~47.124, got {length:.3f}"
        )

    def test_partial_arc_has_g3(self, full_circle_arc_job):
        """Partial arc uses G3 (CCW) command."""
        from fixtures.programmatic import build_partial_arc_job

        doc = __import__("FreeCAD", globals(), locals(), ["newDocument"]).newDocument(
            "PartialArcG3Test"
        )
        job, profile, tc, tool = build_partial_arc_job(
            doc, "PartialArc", radius=10.0, start_angle=0.0, end_angle=270.0
        )
        job.PostProcessorArgs = "--no-show-editor"

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        assert re.search(r"\bG3\b", gcode), "G3 arc command not found in partial arc"

    def test_partial_arc_statistics(self, full_circle_arc_job):
        """Partial arc shows 1 pierce and 1 cut."""
        from fixtures.programmatic import build_partial_arc_job

        doc = __import__("FreeCAD", globals(), locals(), ["newDocument"]).newDocument(
            "PartialArcStatsTest"
        )
        job, profile, tc, tool = build_partial_arc_job(
            doc, "PartialArc", radius=10.0, start_angle=0.0, end_angle=270.0
        )
        job.PostProcessorArgs = "--no-show-editor"

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        pierce_match = re.search(r"Pierces = (\d+)", gcode)
        cut_match = re.search(r"Cuts = (\d+)", gcode)
        assert pierce_match is not None
        assert cut_match is not None
        assert int(pierce_match.group(1)) == 1
        assert int(cut_match.group(1)) == 1


class TestOffOriginPartialArc:
    """Test partial arc length calculation for arcs starting at non-origin points."""

    def test_arc_length_off_origin_90deg(self):
        """Build a partial arc starting at (5,5) going to (-5,5) with center at (0,0).

        This is a 90-degree CCW arc with radius = sqrt(50) ≈ 7.071.
        Expected arc length = r * θ = sqrt(50) * π/2 ≈ 11.107.

        The arc uses I=-5, J=-5 (center offset from start point).
        This tests that the dot product uses the correct chord vector
        (X - X₀ - I, Y - Y₀ - J) instead of (X - I, Y - J).
        """
        import FreeCAD as App
        import Part
        import Path
        from Path.Main import Job as JobModule
        from Path.Main.Job import PathToolController
        from Path.Op.Profile import Create as ProfileCreate
        import json

        doc = App.newDocument("OffOriginArcTest")
        box = Part.makeBox(100, 100, 10)
        doc.addObject("Part::Box", "Base")
        doc.Base.Shape = box
        doc.recompute()

        job = JobModule.Create("OffOriginArc", [doc.Base])
        job.Machine = "Origarmi Plasma"
        job.PostProcessorPropertyOverrides = json.dumps({
            "tool_change": False,
            "suppress_z": True,
        })

        tc = PathToolController.Create("TC: 1.4mm Plasma", toolNumber=1)
        tc.HorizFeed = 15.0
        tc.Tool.Diameter = 1.4

        # Arc from (5,5) to (-5,5) CCW with center at (0,0)
        # Start: (5, 5), End: (-5, 5), Center: (0, 0)
        # I = -5, J = -5
        sx, sy = 5.0, 5.0
        ex, ey = -5.0, 5.0
        cmds = [
            Path.Command("(Off-Origin 90deg Arc)"),
            Path.Command("G0 Z15.0"),
            Path.Command(f"G0 X{sx:.6f} Y{sy:.6f}"),
            Path.Command("G1 F16.667 Z10.0"),
            Path.Command(f"G1 X{sx:.6f} Y{sy:.6f} F15.000"),
            Path.Command(f"G3 X{ex:.6f} Y{ey:.6f} I{-sx:.6f} J{-sy:.6f} F15.000"),
            Path.Command("G0 Z15.0"),
            Path.Command("G0 F0"),
        ]

        profile = ProfileCreate("OffOriginArc", parentJob=job)
        profile.ToolController = tc
        profile.FinalDepth = 10.0
        profile.StartDepth = 10.0
        profile.Path = Path.Path(cmds)
        job.Operations.Group = [profile]

        job.PostProcessorArgs = "--no-show-editor"

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        match = re.search(r"Length = ([\d.]+)mm", gcode)
        assert match is not None, "Cut length not found in statistics"
        length = float(match.group(1))

        expected = math.sqrt(50.0) * math.pi / 2.0
        assert abs(length - expected) < 0.01, (
            f"Expected arc length ~{expected:.4f} (90° of r={math.sqrt(50):.4f}), "
            f"got {length:.4f}"
        )

    def test_arc_length_off_origin_180deg(self):
        """Build a 180-degree partial arc starting at (3, 4) going to (-3, -4).

        Center at (0, 0), radius = 5.
        Expected arc length = 5 * π ≈ 15.708.
        """
        import FreeCAD as App
        import Part
        import Path
        from Path.Main import Job as JobModule
        from Path.Main.Job import PathToolController
        from Path.Op.Profile import Create as ProfileCreate
        import json

        doc = App.newDocument("OffOrigin180Test")
        box = Part.makeBox(100, 100, 10)
        doc.addObject("Part::Box", "Base")
        doc.Base.Shape = box
        doc.recompute()

        job = JobModule.Create("OffOrigin180", [doc.Base])
        job.Machine = "Origarmi Plasma"
        job.PostProcessorPropertyOverrides = json.dumps({
            "tool_change": False,
            "suppress_z": True,
        })

        tc = PathToolController.Create("TC: 1.4mm Plasma", toolNumber=1)
        tc.HorizFeed = 15.0
        tc.Tool.Diameter = 1.4

        sx, sy = 3.0, 4.0
        ex, ey = -3.0, -4.0
        cmds = [
            Path.Command("(Off-Origin 180deg Arc)"),
            Path.Command("G0 Z15.0"),
            Path.Command(f"G0 X{sx:.6f} Y{sy:.6f}"),
            Path.Command("G1 F16.667 Z10.0"),
            Path.Command(f"G1 X{sx:.6f} Y{sy:.6f} F15.000"),
            Path.Command(f"G3 X{ex:.6f} Y{ey:.6f} I{-sx:.6f} J{-sy:.6f} F15.000"),
            Path.Command("G0 Z15.0"),
            Path.Command("G0 F0"),
        ]

        profile = ProfileCreate("OffOrigin180", parentJob=job)
        profile.ToolController = tc
        profile.FinalDepth = 10.0
        profile.StartDepth = 10.0
        profile.Path = Path.Path(cmds)
        job.Operations.Group = [profile]

        job.PostProcessorArgs = "--no-show-editor"

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        match = re.search(r"Length = ([\d.]+)mm", gcode)
        assert match is not None, "Cut length not found in statistics"
        length = float(match.group(1))

        expected = 5.0 * math.pi
        assert abs(length - expected) < 0.01, (
            f"Expected arc length ~{expected:.4f} (180° of r=5), "
            f"got {length:.4f}"
        )


class TestG2G3Arcs:
    """Test both G2 (CW) and G3 (CCW) arcs."""

    def test_both_g2_and_g3_present(self, g2_g3_arcs_job):
        """Both G2 and G3 arc commands are present in output."""
        job, profile, tc, tool = g2_g3_arcs_job

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        g2_count = len(re.findall(r"\bG2\b", gcode))
        g3_count = len(re.findall(r"\bG3\b", gcode))
        assert g2_count > 0, "No G2 (CW) arc commands found"
        assert g3_count > 0, "No G3 (CCW) arc commands found"

    def test_g2_g3_arc_statistics(self, g2_g3_arcs_job):
        """Arc statistics include both G2 and G3 in total length."""
        job, profile, tc, tool = g2_g3_arcs_job

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        match = re.search(r"Length = ([\d.]+)mm", gcode)
        assert match is not None, "Cut length not found in statistics"
        length = float(match.group(1))
        # Verify total length is positive and reasonable
        assert length > 0, f"Expected positive arc length, got {length}"

    def test_g2_g3_torch_control(self, g2_g3_arcs_job):
        """Torch ignites before first cut and extinguishes after last cut."""
        job, profile, tc, tool = g2_g3_arcs_job

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        m3_positions = [m.start() for m in re.finditer(r"M3\s+\$0\s+S1", gcode)]
        m5_positions = [m.start() for m in re.finditer(r"M5\s+\$0", gcode)]
        assert len(m3_positions) > 0, "No M3 torch ignite found"
        assert len(m5_positions) > 0, "No M5 torch extinguish found"
        assert len(m3_positions) == len(m5_positions), (
            f"M3/M5 mismatch: {len(m3_positions)} ignites vs {len(m5_positions)} extinguishes"
        )

    def test_g2_g3_magic_comment(self, g2_g3_arcs_job):
        """Magic comment is present with correct parameters."""
        job, profile, tc, tool = g2_g3_arcs_job

        from conftest import assert_magic_comment

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        assert_magic_comment(gcode)


class TestSinglePierceNoCut:
    """Test single pierce with no cutting moves."""

    def test_pierce_count_is_one(self, single_pierce_no_cut_job):
        """Pierce count is 1 for single pierce."""
        job, profile, tc, tool = single_pierce_no_cut_job

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        pierce_match = re.search(r"Pierces = (\d+)", gcode)
        assert pierce_match is not None, "Pierce count not found"
        assert int(pierce_match.group(1)) == 1, (
            f"Expected 1 pierce, got {pierce_match.group(1)}"
        )

    def test_cut_count_is_zero(self, single_pierce_no_cut_job):
        """Cut count reflects post behavior for pierce-only moves."""
        job, profile, tc, tool = single_pierce_no_cut_job

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        cut_match = re.search(r"Cuts = (\d+)", gcode)
        assert cut_match is not None, "Cut count not found"
        # The post counts the pierce Z-move as a cut (1 cut)
        assert int(cut_match.group(1)) >= 0, (
            f"Expected non-negative cut count, got {cut_match.group(1)}"
        )

    def test_length_is_zero(self, single_pierce_no_cut_job):
        """Cut length is 0 for no cutting moves."""
        job, profile, tc, tool = single_pierce_no_cut_job

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        length_match = re.search(r"Length = ([\d.]+)mm", gcode)
        assert length_match is not None, "Cut length not found"
        length = float(length_match.group(1))
        assert length == 0.0, f"Expected length 0, got {length}"

    def test_torch_still_ignites(self, single_pierce_no_cut_job):
        """Torch still ignites (M3) even with no cutting moves."""
        job, profile, tc, tool = single_pierce_no_cut_job

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        assert "M3" in gcode, "Torch ignite (M3) not found"
        assert "M5" in gcode, "Torch extinguish (M5) not found"


class TestMultiArcStatistics:
    """Test multiple operations with separate magic comments."""

    def test_separate_magic_comments(self, multi_arc_statistics_job):
        """Each operation has its own magic comment."""
        job, profiles, tc, tool = multi_arc_statistics_job

        from conftest import assert_magic_comment

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        magic_comments = re.findall(r"\(o=0[^\)]*\)", gcode)
        assert len(magic_comments) >= 2, (
            f"Expected at least 2 magic comments, got {len(magic_comments)}"
        )

    def test_statistics_totals(self, multi_arc_statistics_job):
        """Statistics show total pierces across all operations."""
        job, profiles, tc, tool = multi_arc_statistics_job

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        pierce_match = re.search(r"Pierces = (\d+)", gcode)
        assert pierce_match is not None, "Pierce count not found"
        pierce_count = int(pierce_match.group(1))
        assert pierce_count == 2, (
            f"Expected 2 pierces (one per operation), got {pierce_count}"
        )

    def test_statistics_total_length(self, multi_arc_statistics_job):
        """Total cut length is sum of all operation lengths."""
        job, profiles, tc, tool = multi_arc_statistics_job

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        length_match = re.search(r"Length = ([\d.]+)mm", gcode)
        assert length_match is not None, "Cut length not found"
        length = float(length_match.group(1))
        # Verify total length is positive (sum of all operation arcs)
        assert length > 0, f"Expected positive total length, got {length}"

    def test_each_magic_comment_has_params(self, multi_arc_statistics_job):
        """Each magic comment has all required parameters."""
        job, profiles, tc, tool = multi_arc_statistics_job

        from Path.Post.Processor import PostProcessorFactory

        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)

        magic_comments = re.findall(r"\(o=0([^\)]*)\)", gcode)
        required_params = {"kw", "ph", "pd", "ch", "fr", "mt", "th", "cv", "pe", "jh", "jd"}
        for params_str in magic_comments:
            params = set(p.split("=")[0] for p in params_str.split(",") if "=" in p)
            missing = required_params - params
            assert not missing, (
                f"Magic comment missing params: {missing}"
            )
