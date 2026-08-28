"""Core Monokrom post processor tests.

Tests:
- PostProcessorFactory resolution
- reinitialize() and export2()
- G-code content assertions (magic comment, HAL feed, torch commands, statistics)
- Property overrides (tool_change)
- Blank G0/G1 suppression
"""
import pytest

from conftest import (
    assert_magic_comment,
    assert_hal_feed,
    assert_torch_commands,
    assert_statistics,
    assert_no_blank_moves,
    assert_gcode_no_magic_comment,
)


class TestPostLoading:
    """Test that the MonokromPlasma post loads and initializes correctly."""

    def test_post_factory_resolves(self, load_monokrom_post):
        """PostProcessorFactory.get_post_processor returns a valid post."""
        assert load_monokrom_post is not None
        assert type(load_monokrom_post).__name__ == "MonokromPlasma"

    def test_export_returns_sections(self, post_gcode):
        """export2() returns a non-empty G-code string."""
        assert len(post_gcode) > 0

    def test_post_reinitialize(self, load_monokrom_post):
        """reinitialize() does not raise."""
        load_monokrom_post.reinitialize()
        sections = load_monokrom_post.export2()
        assert sections is not None


class TestMagicComment:
    """Test magic comment injection in G-code output."""

    def test_magic_comment_exists(self, post_gcode):
        """Magic comment (o=0,...) is present in default mode."""
        comment = assert_magic_comment(post_gcode)
        assert comment.startswith("(o=0")

    def test_magic_comment_params(self, post_gcode):
        """Magic comment contains expected parameters."""
        assert_magic_comment(post_gcode, {
            "kw": pytest.approx(1.5, rel=1e-2),
            "ph": pytest.approx(10.0, rel=1e-2),
            "pd": pytest.approx(0.3, rel=1e-2),
            "ch": pytest.approx(10.0, rel=1e-2),
            "fr": pytest.approx(900.0, rel=1e-2),
            "mt": pytest.approx(8.0, rel=1e-2),
            "th": "1",
        })

    def test_magic_comment_has_mc(self, post_gcode):
        """Magic comment includes material type code (mc=) by default."""
        assert "mc=" in post_gcode, "mc= parameter missing from magic comment"


class TestHalFeed:
    """Test HAL feed rate reference in G-code output."""

    def test_hal_feed_present(self, post_gcode):
        """HAL feed reference F#<_hal[plasmac.cut-feed-rate]> is present."""
        assert_hal_feed(post_gcode)


class TestTorchControl:
    """Test torch ignition/extinguishment commands."""

    def test_torch_commands_present(self, post_gcode):
        """M3 (ignite) and M5 (extinguish) commands are present."""
        assert_torch_commands(post_gcode)


class TestStatistics:
    """Test statistics section in G-code output."""

    def test_statistics_present(self, post_gcode):
        """Statistics section with pierce count is present."""
        assert_statistics(post_gcode)


class TestPostamble:
    """Test postamble content including M159 reset command."""

    def test_m159_reset_present(self, post_gcode):
        """M159 pierce mode reset is emitted in postamble."""
        assert "M159 P601 Q0" in post_gcode, (
            "M159 pierce mode reset not found in output"
        )


class TestBlankMoves:
    """Test that blank G0/G1 lines are suppressed."""

    def test_no_blank_g0_g1(self, post_gcode):
        """No bare G0 or G1 lines (with no parameters) in output."""
        assert_no_blank_moves(post_gcode)


class TestImperialUnits:
    """Test imperial unit output in magic comment and statistics."""

    def test_imperial_magic_comment_params(self, imperial_post_gcode):
        """Magic comment params are divided by 25.4 in imperial mode."""
        import re

        match = re.search(r"\(o=0([^\)]*)\)", imperial_post_gcode)
        assert match is not None
        params = dict(
            p.split("=", 1)
            for p in match.group(1).split(",")
            if "=" in p
        )
        # kerf=1.5mm → 0.05906 in
        assert float(params["kw"]) == pytest.approx(1.5 / 25.4, rel=1e-2)
        # pierce_height=10mm → 0.3937 in
        assert float(params["ph"]) == pytest.approx(10.0 / 25.4, rel=1e-2)
        # feed_rate=900mm/min → 35.433 in/min
        assert float(params["fr"]) == pytest.approx(900.0 / 25.4, rel=1e-2)

    def test_imperial_statistics_display(self, imperial_post_gcode):
        """Statistics shows inch suffix, not mm."""
        import re

        stats_section = imperial_post_gcode.split("statistics")[1]
        assert '"' in stats_section
        assert "mm" not in stats_section

    def test_imperial_precision(self, imperial_post_gcode):
        """Imperial params use 4 decimal places (PRECISION=4)."""
        import re

        match = re.search(r"\(o=0([^\)]*)\)", imperial_post_gcode)
        assert match is not None
        params_str = match.group(1)
        params = dict(
            p.split("=", 1)
            for p in params_str.split(",")
            if "=" in p and p != "o=0"
        )
        for param in ["kw", "ph", "pd", "ch", "fr", "mt"]:
            value = params[param]
            decimals = len(value.split(".")[1])
            assert decimals == 4, (
                f"Param {param}={value} has {decimals} decimals, expected 4"
            )


class TestToolChangeOverride:
    """Test tool_change property override (Tx M6 format)."""

    @pytest.mark.parametrize(
        "apply_override",
        [{"tool_change": True}],
        indirect=True,
    )
    def test_tool_change_skips_magic_comment(self, apply_override):
        """When tool_change=True, no magic comment is injected."""
        sections = apply_override.export2()
        gcode = "\n".join(text for _, text in sections)
        assert_gcode_no_magic_comment(gcode)

    @pytest.mark.parametrize(
        "apply_override",
        [{"tool_change": True}],
        indirect=True,
    )
    def test_tool_change_produces_output(self, apply_override):
        """When tool_change=True, G-code is still produced."""
        sections = apply_override.export2()
        assert sections is not None
        assert len(sections) > 0
        gcode = "\n".join(text for _, text in sections)
        assert len(gcode) > 0
