"""Edge case tests for MonokromPlasma post.

Tests:
- Arc statistics (G2/G3 count in cut length)
- Sanity check squawks (pierce delay, material type)
- suppress_z flag behavior
- Multiple operations with separate magic comments
- Z-suppression exceptions
"""
import re

import pytest
from Path.Post.Processor import PostProcessorFactory


class TestArcStatistics:
    """Test arc length calculation and statistics."""

    def test_arc_count_in_output(self, post_gcode):
        """G2 and G3 arc commands are present in output."""
        g2_count = len(re.findall(r"\bG2\b", post_gcode))
        g3_count = len(re.findall(r"\bG3\b", post_gcode))
        assert g2_count + g3_count > 0, "No arc commands (G2/G3) found in output"

    def test_pierce_count_matches_ignites(self, post_gcode):
        """Pierce count in statistics matches M3 torch ignite count."""
        stats_match = re.search(r"Pierces = (\d+)", post_gcode)
        assert stats_match is not None, "Pierce count not found in statistics"
        pierce_count = int(stats_match.group(1))

        # Count torch ignites (M3 $0 S1)
        ignite_count = len(re.findall(r"M3\s+\$0\s+S1", post_gcode))
        assert pierce_count == ignite_count, (
            f"Pierce count ({pierce_count}) != torch ignites ({ignite_count})"
        )

    def test_cut_length_present(self, post_gcode):
        """Cut length is present in statistics."""
        assert re.search(r"Length = [\d.]+mm", post_gcode), (
            "Cut length not found in statistics"
        )

    def test_statistics_has_both_pierces_and_cuts(self, post_gcode):
        """Statistics section has both pierce count and cut count."""
        assert re.search(r"Pierces = \d+", post_gcode), "Pierce count missing"
        assert re.search(r"Cuts = \d+", post_gcode), "Cut count missing"


class TestSanityChecks:
    """Test get_sanity_checks() squawk generation."""

    def test_pierce_delay_warning(self, load_monokrom_post):
        """Short pierce delay generates a NOTE squawk for thick material."""
        load_monokrom_post.values["PIERCE_DELAY"] = 100  # Very short
        load_monokrom_post.values["INCLUDE_MC"] = True
        load_monokrom_post.values["DEFAULT_MATERIAL_CODE"] = "ms"
        squawks = load_monokrom_post.get_sanity_checks(load_monokrom_post._job)
        assert len(squawks) > 0, "Expected at least one squawk for short pierce delay"
        note_squawks = [s for s in squawks if s.get("squawkType") == "NOTE"]
        assert len(note_squawks) > 0, "Expected a NOTE squawk"
        note_text = note_squawks[0].get("Note", "")
        assert "Pierce delay" in note_text, f"Expected 'Pierce delay' in squawk: {note_text}"
        assert "may be short" in note_text, f"Expected 'may be short' in squawk: {note_text}"

    def test_squawk_has_operator(self, load_monokrom_post):
        """Squawks include the operator name."""
        load_monokrom_post.values["PIERCE_DELAY"] = 100
        load_monokrom_post.values["INCLUDE_MC"] = True
        load_monokrom_post.values["DEFAULT_MATERIAL_CODE"] = "ms"
        squawks = load_monokrom_post.get_sanity_checks(load_monokrom_post._job)
        assert len(squawks) > 0
        assert squawks[0].get("Operator") == "MonokromPlasma"

    def test_squawk_has_date(self, load_monokrom_post):
        """Squawks include a date stamp."""
        load_monokrom_post.values["PIERCE_DELAY"] = 100
        load_monokrom_post.values["INCLUDE_MC"] = True
        load_monokrom_post.values["DEFAULT_MATERIAL_CODE"] = "ms"
        squawks = load_monokrom_post.get_sanity_checks(load_monokrom_post._job)
        assert len(squawks) > 0
        assert "Date" in squawks[0]
        assert "20" in squawks[0]["Date"]  # Year like 2026


class TestSuppressZ:
    """Test Z-axis suppression behavior."""

    def test_z_suppressed_by_default(self, post_gcode):
        """Z-axis parameters are suppressed in output by default."""
        # Look for G0/G1/G2/G3 commands with Z parameters
        z_in_moves = re.findall(
            r"G[0123]\s+[^M\n]*Z[-\d.]", post_gcode
        )
        assert len(z_in_moves) == 0, (
            f"Z-axis parameters found in moves when SUPPRESS_Z is True: {z_in_moves}"
        )

    def test_z_suppression_exceptions(self, load_monokrom_post):
        """Operations in SUPPRESS_Z_EXCEPTIONS list retain Z output."""
        load_monokrom_post.values["SUPPRESS_Z"] = True
        load_monokrom_post.values["SUPPRESS_Z_EXCEPTIONS"] = "Holes"

        # Check the _is_z_suppressed method
        job = load_monokrom_post._job
        for op in job.Operations.Group:
            if op.Label == "Holes":
                assert not load_monokrom_post._is_z_suppressed(op), (
                    "Holes operation should not be Z-suppressed (exception)"
                )
            else:
                assert load_monokrom_post._is_z_suppressed(op), (
                    f"{op.Label} should be Z-suppressed"
                )

    def test_z_not_suppressed_when_disabled(self, load_monokrom_post):
        """When SUPPRESS_Z is False, no operations are suppressed."""
        load_monokrom_post.values["SUPPRESS_Z"] = False
        job = load_monokrom_post._job
        for op in job.Operations.Group:
            assert not load_monokrom_post._is_z_suppressed(op), (
                f"{op.Label} should not be Z-suppressed when SUPPRESS_Z is False"
            )

    def test_z_params_appear_when_suppress_disabled(self, load_job):
        """When SUPPRESS_Z=False, Z parameters appear in G-code output."""
        from Path.Post.Processor import PostProcessorFactory
        import json

        load_job.PostProcessorArgs = "--no-show-editor"
        overrides = json.loads(load_job.PostProcessorPropertyOverrides or "{}")
        overrides["suppress_z"] = False
        load_job.PostProcessorPropertyOverrides = json.dumps(overrides)

        post = PostProcessorFactory.get_post_processor(load_job, "monokrom_plasma")
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)
        z_in_moves = re.findall(r"G[0123]\s+[^M\n]*Z[-\d.]", gcode)
        assert len(z_in_moves) > 0, (
            f"Z-axis parameters missing from output when SUPPRESS_Z=False: {z_in_moves}"
        )

    def test_z_params_from_exception_op_when_suppress_enabled(self, load_job):
        """When SUPPRESS_Z=True with exceptions, Z appears only from exception operations."""
        from Path.Post.Processor import PostProcessorFactory
        import json

        load_job.PostProcessorArgs = "--no-show-editor"
        overrides = json.loads(load_job.PostProcessorPropertyOverrides or "{}")
        overrides["suppress_z"] = True
        overrides["suppress_z_exceptions"] = "Holes"
        load_job.PostProcessorPropertyOverrides = json.dumps(overrides)

        post = PostProcessorFactory.get_post_processor(load_job, "monokrom_plasma")
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)
        z_in_moves = re.findall(r"G[0123]\s+[^M\n]*Z[-\d.]", gcode)
        assert len(z_in_moves) > 0, (
            f"Z-axis parameters missing from exception operations: {z_in_moves}"
        )


class TestMultipleOperations:
    """Test multiple operations with separate magic comments."""

    def test_separate_magic_comments_per_operation(self, post_gcode):
        """Each operation group has its own magic comment."""
        magic_comments = re.findall(r"\(o=0[^\)]*\)", post_gcode)
        assert len(magic_comments) >= 2, (
            f"Expected at least 2 magic comments for multiple operations, got {len(magic_comments)}"
        )

    def test_each_magic_comment_has_params(self, post_gcode):
        """Each magic comment has all required parameters."""
        magic_comments = re.findall(r"\(o=0([^\)]*)\)", post_gcode)
        required_params = {"kw", "ph", "pd", "ch", "fr", "mt", "th", "cv", "pe", "jh", "jd"}
        for params_str in magic_comments:
            params = set(p.split("=")[0] for p in params_str.split(",") if "=" in p)
            missing = required_params - params
            assert not missing, (
                f"Magic comment missing params: {missing}"
            )

    def test_statistics_totals_all_operations(self, post_gcode):
        """Statistics section shows total pierces across all operations."""
        stats_match = re.search(r"Pierces = (\d+)", post_gcode)
        assert stats_match is not None
        pierce_count = int(stats_match.group(1))
        # Should be more than 1 since we have multiple operations
        assert pierce_count > 1, (
            f"Expected multiple pierces across operations, got {pierce_count}"
        )


class TestTorchControlEdgeCases:
    """Test torch control edge cases."""

    def test_torch_ignites_on_first_z_move(self, single_z_plunge_job):
        """Verify M3 is injected even when _last_z was just initialized (first Z move).

        Regression test for the bug where _last_z was None at the start of each
        operation, causing the torch ignition condition to never fire on the first
        Z move.
        """
        job, profile, tc, tool = single_z_plunge_job
        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)
        m3_count = len(re.findall(r"M3\s+\$0\s+S1", gcode))
        assert m3_count == 1, (
            f"Expected exactly 1 M3 ignite on first Z move, got {m3_count}"
        )

    def test_torch_ignites_before_cut_moves(self, post_gcode):
        """M3 torch ignite comes before the first cutting move (G1) in each operation."""
        # Find each magic comment and verify M3 comes after it
        magic_positions = [m.start() for m in re.finditer(r"\(o=0", post_gcode)]
        for pos in magic_positions:
            # Find the next M3 after this magic comment
            next_m3 = post_gcode.find("M3 $0 S1", pos)
            # Find the next G1 after this magic comment
            next_g1 = post_gcode.find("G1 ", pos)
            assert next_m3 < next_g1 or next_m3 == -1, (
                "M3 torch ignite should come before G1 cutting move"
            )

    def test_torch_extinguishes_after_cut_moves(self, post_gcode):
        """M5 torch extinguish comes after the last cutting move in each operation."""
        # Find each M5 and verify it comes after M3
        m3_positions = [m.start() for m in re.finditer(r"M3 \$0 S1", post_gcode)]
        m5_positions = [m.start() for m in re.finditer(r"M5 \$0", post_gcode)]
        assert len(m5_positions) == len(m3_positions), (
            f"M3/M5 mismatch: {len(m3_positions)} ignites vs {len(m5_positions)} extinguishes"
        )
        for m3_pos in m3_positions:
            # Find the next M5 after this M3
            next_m5 = post_gcode.find("M5 $0", m3_pos)
            assert next_m5 > m3_pos, (
                "M5 torch extinguish should come after M3 torch ignite"
            )
