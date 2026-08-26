"""Magic comment format validation tests.

Tests:
- Param order in o=0,... comment
- Optional params (ca, mc, na) presence/absence
- Valid ranges and formatting
"""
import re

import pytest

from conftest import (
    assert_magic_comment,
    load_job,
    apply_override,
    assert_gcode_no_magic_comment,
)
from Path.Post.Processor import PostProcessorFactory


# Expected param order in the magic comment
EXPECTED_PARAM_ORDER = [
    "o=0", "kw", "ph", "pd", "ch", "fr", "mt", "th", "cv",
    "pe", "jh", "jd", "ca", "mc", "na",
]


class TestParamOrder:
    """Test that magic comment params appear in the correct order."""

    def test_param_order(self, post_gcode):
        """Params appear in the expected order."""
        match = re.search(r"\(o=0([^\)]*)\)", post_gcode)
        assert match is not None, "Magic comment not found"
        params_str = match.group(1)
        params = [p.split("=", 1)[0] for p in params_str.split(",") if "=" in p]

        # Required params after o=0 must appear in this order
        required_order = ["kw", "ph", "pd", "ch", "fr", "mt", "th", "cv", "pe", "jh", "jd"]
        indices = []
        for expected in required_order:
            assert expected in params, f"Required param '{expected}' missing from magic comment"
            indices.append(params.index(expected))

        for i in range(1, len(indices)):
            assert indices[i] > indices[i - 1], (
                f"Param '{required_order[i]}' not after '{required_order[i - 1]}'"
            )


class TestOptionalParams:
    """Test optional params (ca, mc, na) presence/absence."""

    def test_mc_present_by_default(self, post_gcode):
        """mc= is present when INCLUDE_MC is True (default)."""
        assert "mc=" in post_gcode, "mc= param missing from magic comment"
        match = re.search(r"mc=([^\s,)]+)", post_gcode)
        assert match is not None, "mc= value not found"
        assert match.group(1) in ("ms", "ss", "al", "cp", "br"), (
            f"Invalid material code: {match.group(1)}"
        )

    def test_mc_absent_when_disabled(self, load_job):
        """mc= is absent when INCLUDE_MC is False."""
        job = load_job
        job.PostProcessorPropertyOverrides = '{"include_mc": false}'
        post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
        post.reinitialize()
        job.PostProcessorArgs = "--no-show-editor"
        sections = post.export2()
        gcode = "\n".join(text for _, text in sections)
        assert "mc=" not in gcode, "mc= param present when INCLUDE_MC is False"

    def test_ca_absent_when_no_cut_amps(self, post_gcode):
        """ca= is absent when tool has no CutAmps set."""
        # The test fixture doesn't set CutAmps, so ca= should not appear
        match = re.search(r"\(o=0([^\)]*)\)", post_gcode)
        assert match is not None
        params_str = match.group(1)
        assert "ca=" not in params_str, (
            "ca= param present in magic comment but tool has no CutAmps"
        )

    def test_na_absent_by_default(self, post_gcode):
        """na= is absent when INCLUDE_NA is False (default)."""
        match = re.search(r"\(o=0([^\)]*)\)", post_gcode)
        assert match is not None
        params_str = match.group(1)
        assert "na=" not in params_str, "na= param present when INCLUDE_NA is False"


class TestParamValues:
    """Test magic comment param value formatting."""

    def test_float_precision(self, post_gcode):
        """Float params use 6 decimal places (metric)."""
        match = re.search(r"\(o=0([^\)]*)\)", post_gcode)
        assert match is not None
        params_str = match.group(1)
        params = dict(p.split("=", 1) for p in params_str.split(",") if "=" in p and p != "o=0")

        float_params = ["kw", "ph", "pd", "ch", "fr", "mt", "pe", "jh", "jd"]
        for param in float_params:
            assert param in params, f"Param {param} not found"
            value = params[param]
            assert "." in value, f"Float param {param}={value} has no decimal point"
            decimals = len(value.split(".")[1])
            assert decimals == 6, f"Param {param}={value} has {decimals} decimals, expected 6"

    def test_int_params(self, post_gcode):
        """Integer params (th, cv) have no decimal point."""
        match = re.search(r"\(o=0([^\)]*)\)", post_gcode)
        assert match is not None
        params_str = match.group(1)
        params = dict(p.split("=", 1) for p in params_str.split(",") if "=" in p and p != "o=0")

        for param in ("th", "cv"):
            assert param in params, f"Param {param} not found"
            value = params[param]
            assert "." not in value, f"Int param {param}={value} has a decimal point"

    def test_o_equals_zero(self, post_gcode):
        """Magic comment starts with o=0."""
        assert re.search(r"\(o=0[,)]", post_gcode), "Magic comment does not start with o=0"

    def test_all_required_params_present(self, post_gcode):
        """All 12 required params are present in the magic comment."""
        match = re.search(r"\(o=0([^\)]*)\)", post_gcode)
        assert match is not None
        params_str = match.group(1)
        params = set(p.split("=", 1)[0] for p in params_str.split(",") if "=" in p and p != "o=0")

        required = {"kw", "ph", "pd", "ch", "fr", "mt", "th", "cv", "pe", "jh", "jd"}
        missing = required - params
        assert not missing, f"Missing required params: {missing}"


class TestToolChangeMagicComment:
    """Test that magic comment is suppressed when tool_change is enabled."""

    @pytest.mark.parametrize(
        "apply_override",
        [{"tool_change": True}],
        indirect=True,
    )
    def test_no_magic_comment_with_tool_change(self, apply_override):
        """Magic comment is not present when tool_change=True."""
        sections = apply_override.export2()
        gcode = "\n".join(text for _, text in sections)
        assert_gcode_no_magic_comment(gcode)

    @pytest.mark.parametrize(
        "apply_override",
        [{"tool_change": True}],
        indirect=True,
    )
    def test_tool_change_has_tx_m6(self, apply_override):
        """Tx M6 format is present when tool_change=True."""
        sections = apply_override.export2()
        gcode = "\n".join(text for _, text in sections)
        assert re.search(r"T\d+ M6", gcode), "Tx M6 format not found when tool_change=True"
