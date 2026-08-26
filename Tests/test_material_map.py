"""MATERIAL_TYPE_MAP lookup tests.

Tests the MATERIAL_TYPE_MAP dict directly.
The _get_material_type_code method is tested indirectly via magic comment mc= param in test_monokrom.py.
"""
import pytest

from monokrom_plasma_post import MATERIAL_TYPE_MAP


class TestMaterialTypeMapDict:
    """Test MATERIAL_TYPE_MAP contains all expected mappings."""

    def test_all_ms_entries(self):
        """All steel entries map to 'ms'."""
        for key in ("steel", "mild steel", "carbon steel", "low carbon steel",
                     "structural steel", "hot rolled steel"):
            assert MATERIAL_TYPE_MAP[key] == "ms"

    def test_all_ss_entries(self):
        """All stainless entries map to 'ss'."""
        for key in ("stainless", "stainless steel", "304", "316", "304l", "316l"):
            assert MATERIAL_TYPE_MAP[key] == "ss"

    def test_all_al_entries(self):
        """All aluminium entries map to 'al'."""
        for key in ("aluminium", "aluminum", "aluminum alloy", "5052", "6061"):
            assert MATERIAL_TYPE_MAP[key] == "al"

    def test_copper_and_brass(self):
        """Copper maps to 'cp', brass maps to 'br'."""
        assert MATERIAL_TYPE_MAP["copper"] == "cp"
        assert MATERIAL_TYPE_MAP["brass"] == "br"

    def test_no_duplicate_codes(self):
        """Each code (ms, ss, al, cp, br) only maps from its material group."""
        codes = set(MATERIAL_TYPE_MAP.values())
        assert codes == {"ms", "ss", "al", "cp", "br"}

    def test_all_codes_covered(self):
        """All 5 material codes have at least one entry."""
        for code in ("ms", "ss", "al", "cp", "br"):
            assert code in MATERIAL_TYPE_MAP.values(), f"Code {code} not found in map"

    def test_case_variants(self):
        """Both 'aluminium' and 'aluminum' map to 'al'."""
        assert MATERIAL_TYPE_MAP["aluminium"] == MATERIAL_TYPE_MAP["aluminum"] == "al"

    def test_total_entries(self):
        """MATERIAL_TYPE_MAP has 19 entries."""
        assert len(MATERIAL_TYPE_MAP) == 19
