# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *   Copyright (c) 2025 james                                                *
# *                                                                         *
# *   This file is part of the FreeCAD CAx development system.              *
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful,            *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Lesser General Public License for more details.                   *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with FreeCAD; if not, write to the Free Software        *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

"""
Monokrom Plasma Post Processor for FreeCAD CAM
Generates G-code compatible with Monokrom Plasma on LinuxCNC.

Outputs the Monokrom 'magic comment' (o=0,...) containing cutting parameters
once per job, HAL feed rate references, and LinuxCNC-specific commands.

Plasma VarSet Fallback
----------------------
When operation-level values (StartDepth, FinalDepth) are 0 or unset, and
tool-level values (diameter) are unavailable, the post processor falls back
to a document-level App::VarSet object.

VarSet identification:
  - Must be an App::VarSet document object
  - Its Label property must be set to "Plasma" (internal Name can be anything)
  - Must be a direct child of the document containing the Job (same level as the Job)

Plasma VarSet variables (all plain floats):
  PierceHeight      - pierce height (fallback for StartDepth)
  CutHeight         - cut height   (fallback for FinalDepth)
  KerfWidth         - kerf width   (fallback for tool diameter)
  MaterialThickness - material thickness (fallback for job stock thickness)

Fallback order for each value:
  1. Operation property (item.StartDepth / item.FinalDepth)
  2. Operation's Base property (item.Base.StartDepth / item.Base.FinalDepth)
  3. Operation's proxy (item.Proxy.StartDepth / item.Proxy.FinalDepth)
  4. Plasma VarSet variable (PierceHeight / CutHeight / KerfWidth / MaterialThickness)
  5. Hardcoded default value

Values of 0 or negative are treated as "not set" and trigger the fallback chain.
"""

from typing import Any, Dict
import copy
import math
import re

from Path.Post.Processor import PostProcessor

from Machine.models.machine import OutputUnits
import Path
import FreeCAD

translate = FreeCAD.Qt.translate

DEBUG = True
if DEBUG:
    Path.Log.setLevel(Path.Log.Level.DEBUG, Path.Log.thisModule())
    Path.Log.trackModule(Path.Log.thisModule())
else:
    Path.Log.setLevel(Path.Log.Level.INFO, Path.Log.thisModule())

Path.Log.debug("monokrom_plasma.py module loaded")

Values = Dict[str, Any]

POST_TYPE = "machine"

# Sanity check: recommended pierce delay calculation constants
# Derived from analysis of Monokrom process database (master-seed-source.csv).
# Higher amperage = shorter pierce delay (inverse relationship).
# Formula: max(floor, base_ms_per_mm * thickness / (amps / reference_amps))
# Where amps is capped at max_amps to prevent unrealistic values.
# These tuned values align with generic_plasma_post (70ms/mm baseline)
# while accounting for the inverse amperage scaling observed in real data.
PIERCE_DELAY_REFERENCE_AMPS = 60    # Reference amperage for the formula
PIERCE_DELAY_BASE_MS_PER_MM = 70    # Base delay at reference amperage (ms/mm)
PIERCE_DELAY_MIN_MS = 200           # Absolute minimum recommended delay (ms)
PIERCE_DELAY_MAX_AMPS = 200         # Cap amperage to prevent unrealistic scaling

# Mapping of FreeCAD material names to Monokrom material type codes
MATERIAL_TYPE_MAP = {
    "304": "ss",
    "304l": "ss",
    "316": "ss",
    "316l": "ss",
    "5052": "al",
    "6061": "al",
    "aluminium": "al",
    "aluminum": "al",
    "aluminum alloy": "al",
    "brass": "br",
    "carbon steel": "ms",
    "copper": "cp",
    "hot rolled steel": "ms",
    "low carbon steel": "ms",
    "mild steel": "ms",
    "steel": "ms",
    "stainless": "ss",
    "stainless steel": "ss",
    "structural steel": "ms",
}


class MonokromPlasma(PostProcessor):
    """
    Post processor for Monokrom Plasma on LinuxCNC.

    Generates G-code with:
    - Magic comment (o=0,...) with cutting parameters once per job
    - HAL feed rate reference: F#<_hal[plasmac.cut-feed-rate]>
    - Torch control (M3 $0 S1 / M5 $0)
    - Material type detection from FreeCAD material name
    - Statistics (pierces, cut length)
    - Metric and inch support
    """

    @classmethod
    def get_common_property_schema(cls):
        """Override common properties with Monokrom-specific defaults."""
        common_props = copy.deepcopy(super().get_common_property_schema())
        # Standard setup
        preamble = []
        preamble.append(";")
        preamble.append(";begin pre-amble")
        preamble.append("G40 (cutter compensation: off)")
        preamble.append("G90 (distance mode: absolute)")
        preamble.append("M52 P1 (adaptive feed: on)")
        preamble.append("M65 P2 (enable THC)")
        preamble.append("M65 P3 (enable torch)")
        preamble.append("M68 E3 Q0 (velocity 100%)")

        postamble = []
        postamble.append(";")
        postamble.append(";begin post-amble")
        # Standard teardown
        postamble.append("G40 (cutter compensation: off)")
        postamble.append("G90 (distance mode: absolute)")
        postamble.append("M65 P2 (enable THC)")
        postamble.append("M65 P3 (enable torch)")
        postamble.append("M68 E3 Q0 (velocity 100%)")
        postamble.append("M5 $-1 (backup stop)")

        for prop in common_props:
            if prop["name"] == "file_extension":
                prop["default"] = "ngc"
            elif prop["name"] == "supports_tool_radius_compensation":
                prop["default"] = True
            elif prop["name"] == "preamble":
                prop["default"] = "\n".join(preamble)
            elif prop["name"] == "postamble":
                prop["default"] = "\n".join(postamble)
            elif prop["name"] == "safetyblock":
                prop["default"] = ""

        return common_props

    @classmethod
    def get_property_schema(cls):
        """
        Return schema for Monokrom-specific configurable properties.

        Each property is a dictionary with the following keys:
        - name: str - Internal property name (used as key in machine.postprocessor_properties)
        - type: str - Property type: 'bool', 'int', 'float', 'str', 'text', 'choice', 'file'
        - label: str - Human-readable label for the UI
        - default: Any - Default value for the property
        - runtime: Bool - True means only appears on the post-process Overview tab, written to .postprocessor_properties
        - help: str - Help text describing the property
        - Additional type-specific keys:
          - For 'int'/'float': min, max, decimals (float only)
          - For 'choice': choices (list of valid values)
          - For 'file': filters (file type filters)
        """
        return [
            {
                "name": "pierce_delay",
                "type": "integer",
                "runtime": True,
                "label": translate("CAM", "Pierce Delay"),
                "default": 300,
                "min": 0,
                "max": 10000,
                "help": translate(
                    "CAM",
                    "Pierce delay in milliseconds to wait after torch ignites before cutting",
                ),
            },
            {
                "name": "default_thc",
                "type": "bool",
                "runtime": True,
                "label": translate("CAM", "Default THC State"),
                "default": True,
                "help": translate(
                    "CAM",
                    "Default state for THC (True=on/1, False=off/0) in magic comment",
                ),
            },
            {
                "name": "include_na",
                "type": "bool",
                "label": translate("CAM", "Include Material Name"),
                "default": False,
                "help": translate(
                    "CAM",
                    "Include material name (na=) parameter in magic comment",
                ),
            },
            {
                "name": "include_mc",
                "type": "bool",
                "label": translate("CAM", "Include Material Type Code"),
                "default": True,
                "help": translate(
                    "CAM",
                    "Include material type code (mc=) parameter in magic comment",
                ),
            },
            {
                "name": "default_material_code",
                "type": "string",
                "label": translate("CAM", "Default Material Type Code"),
                "default": "ms",
                "help": translate(
                    "CAM",
                    "Default material type code when material name cannot be mapped. "
                    "Valid codes: ms (steel), ss (stainless), al (aluminium), "
                    "cp (copper), br (brass)",
                ),
            },
            {
                "name": "output_line_numbers",
                "type": "bool",
                "runtime": True,
                "label": translate("CAM", "Output Line Numbers"),
                "default": False,
                "help": translate(
                    "CAM",
                    "Output line numbers (Nxxxx) before each G-code block",
                ),
            },
            {
                "name": "suppress_z",
                "type": "bool",
                "runtime": True,
                "label": translate("CAM", "Suppress Z-axis Output"),
                "default": True,
                "help": translate(
                    "CAM",
                    "When True, Z-axis parameters are stripped from all G-code output. "
                    "Useful for plasma cutting where Z is controlled by the machine controller. "
                    "Set to False for operations that need Z output (drilling, scribing).",
                ),
            },
            {
                "name": "suppress_z_exceptions",
                "type": "string",
                "label": translate("CAM", "Z-Suppression Exceptions"),
                "default": "",
                "help": translate(
                    "CAM",
                    "Comma-separated list of operation labels that should output Z-axis "
                    "even when suppress_z is True. Example: 'Drill,Hole'",
                ),
            },
            {
                "name": "tool_change",
                "type": "bool",
                "runtime": True,
                "label": translate("CAM", "Output Tool Change Commands"),
                "default": False,
                "help": translate(
                    "CAM",
                    "When True, outputs tool change commands (T2 M6) and skips the magic comment. "
                    "When False (default), suppresses tool change and injects the magic comment.",
                ),
            },
        ]

    def __init__(
        self,
        job,
        tooltip=translate("CAM", "Monokrom Plasma post processor for LinuxCNC"),
        tooltipargs=[],
        units="Metric",
    ) -> None:
        super().__init__(
            job=job,
            tooltip=tooltip,
            tooltipargs=tooltipargs,
            units=units,
        )
        Path.Log.debug("Monokrom Plasma post processor initialized.")

        # Torch commands with LinuxCNC plasma extensions
        # Use valid G-code base commands with annotations for custom output
        self.TorchIgniteCommand = Path.Command("M3")
        self.TorchIgniteCommand.addAnnotations({"torch": "ignite"})
        self.TorchExtinguishCommand = Path.Command("M5")
        self.TorchExtinguishCommand.addAnnotations({"torch": "extinguish"})

        # State tracking
        self._torch_active = False
        self._last_z = None
        self._pierce_count = 0
        self._cut_length = 0.0

    def apply_configuration_bundle(self, overrides=None):
        """Override to preserve custom values after the base resets self.values."""
        super().apply_configuration_bundle(overrides)
        # init_values() handles the bool→string conversion for TOOL_CHANGE
        self.init_values(self.values)

    def init_values(self, values: Values) -> None:
        """Initialize values used throughout the postprocessor."""
        Path.Log.debug("--- init_values ---")
        # Save TOOL_CHANGE before super().init_values() resets it to ""
        tc = values.get("TOOL_CHANGE")
        saved_preamble = values.get("PREAMBLE")
        saved_postamble = values.get("POSTAMBLE")
        saved_safetyblock = values.get("SAFETYBLOCK")
        saved_machine_name = values.get("MACHINE_NAME")
        
        # Path.Log.debug(f"TOOL_CHANGE value tc={tc} : before super.init_values call")
        # Path.Log.debug(f"pre super PREAMBLE = {values.get('PREAMBLE')}")
        super().init_values(values)
        Path.Log.debug(f"post super PREAMBLE = {values.get('PREAMBLE')}")
        
        if saved_preamble is not None:
            values["PREAMBLE"] = saved_preamble
        if saved_postamble is not None:
            values["POSTAMBLE"] = saved_postamble
        if saved_safetyblock is not None:
            values["SAFETYBLOCK"] = saved_safetyblock
        if saved_machine_name is not None:
            values["MACHINE_NAME"] = saved_machine_name
        
        values["POSTPROCESSOR_FILE_NAME"] = __name__

        # Parameter order for G-code output
        values["PARAMETER_ORDER"] = "XYZABCIJFSTQRLHDP"

        # Unit handling - use OutputUnits enum to match base class expectations
        if self.units == "Imperial":
            values["OUTPUT_UNITS"] = OutputUnits.IMPERIAL
            values["UNITS_PER_MM"] = 25.4
            values["PRECISION"] = 4
        else:
            values["OUTPUT_UNITS"] = OutputUnits.METRIC
            values["UNITS_PER_MM"] = 1
            values["PRECISION"] = 6

        # Line numbers
        values["LINE_NUMBERS"] = self.values.get("OUTPUT_LINE_NUMBERS", False)

        # Restore TOOL_CHANGE from boolean to string:
        # True → "M6" (output tool change + skip magic comment)
        # False → "" (suppress tool change + inject magic comment)
        if isinstance(tc, bool):
            values["TOOL_CHANGE"] = "M6" if tc else ""

    def _expand_prefix(self, postables):
        """Build and inject the LinuxCNC-specific preamble."""
        Path.Log.debug("--- _expand_prefix ---")
        preamble = []

        # Units
        if self.values["OUTPUT_UNITS"] == OutputUnits.IMPERIAL:
            preamble.append("G20 (units: inches)")
        else:
            preamble.append("G21 (units: metric)")

        # Path blending tolerances
        if self.values["OUTPUT_UNITS"] == OutputUnits.IMPERIAL:
            preamble.append('G64 P0.01 Q0.001 (tracking tolerances: 0.001")')
        else:
            preamble.append("G64 P0.0254 Q0.025 (tracking tolerances: 0.0254mm)")

        if self.values["PREAMBLE"] is None:
            Path.Log.debug("value PREAMBLE was NONE")
            self.values["PREAMBLE"] = ""

        Path.Log.debug(f"--- PREAMBLE = {self.values['PREAMBLE']}")

        self.values["PREAMBLE"] += "\n".join(preamble)
        super()._expand_prefix(postables)

    def _expand_postprocessor_commands(self, postables):
        """Apply Monokrom-specific transformations to postables."""
        Path.Log.debug("MonokromPlasma: Applying Monokrom-specific transformations")
        self._inject_magic_comment(postables)
        self._inject_torch_control(postables)
        self._calculate_statistics(postables)
        self._set_postamble()

    def _is_z_suppressed(self, operation):
        """Check if Z-axis output should be suppressed for the given operation.

        Returns True if Z should be suppressed, False if it should be kept.
        """
        if not self.values.get("SUPPRESS_Z", False):
            return False

        exceptions_str = self.values.get("SUPPRESS_Z_EXCEPTIONS", "")
        if not exceptions_str:
            return True

        exceptions = {name.strip() for name in exceptions_str.split(",") if name.strip()}
        op_label = getattr(operation, "Label", "") if operation else ""
        return op_label not in exceptions

    def _convert_move(self, command):
        """Convert move commands to G-code, with optional Z and F suppression.

        When SUPPRESS_Z is True (for plasma cutting), Z and F parameters are
        stripped from all move commands except for operations listed in
        SUPPRESS_Z_EXCEPTIONS (e.g., Drill, Scribe).
        Also suppresses bare commands that would output only a command name
        with no parameter letters (e.g., "G0" with no X/Y/Z).
        """
        if self._is_z_suppressed(self._operation):
            # Create a copy of parameters without Z or F
            params = {k: v for k, v in command.Parameters.items() if k not in ("Z", "F")}
            command = Path.Command(command.Name, params, command.Annotations)

        result = super()._convert_move(command)
        if not result:
            return result

        # Suppress blank move commands that are artifacts of parameter stripping
        # G0 and G1 without parameters should never appear in output
        if command.Name in ("G0", "G1") and not command.Parameters:
            return None

        return result

    def _inject_magic_comment(self, postables):
        """Inject the Monokrom magic comment (o=0,...) once before the first operation.

        If TOOL_CHANGE is enabled (actual M6 commands are output), the magic
        comment is skipped — Monokrom derives parameters from the tool number
        in the Tx M6 command instead.
        """
        if self.values["TOOL_CHANGE"]:
            return

        precision = self.values["PRECISION"]
        units_per_mm = self.values["UNITS_PER_MM"]
        first_op_seen = False
        for section_name, sublist in postables:
            for item in sublist:
                if first_op_seen:
                    continue
                if not hasattr(item, "Path") or not item.Path:
                    continue

                # Only inject into operations, not fixtures or tool controllers
                if getattr(item, "item_type", None) != "operation":
                    continue

                first_op_seen = True

                # Get operation heights
                pierce_height = self._get_operation_height(item, "StartDepth", 3.5)
                cut_height = self._get_operation_height(item, "FinalDepth", 1.5)

                # Get tool parameters
                tool = getattr(item, "Tool", None)
                if tool:
                    kerf = float(getattr(tool, "Diameter", 1.5))
                    end_delay = float(getattr(tool, "EndDelay", 0))
                    thc_enable = getattr(tool, "THCEnable", None)
                    cut_volts = getattr(tool, "CutVolts", None)
                    cut_amps = getattr(tool, "CutAmps", None)
                    pj_height = float(getattr(tool, "PuddleJumpHeight", 0)) if getattr(tool, "PuddleJumpHeight", None) is not None else None
                    pj_delay = float(getattr(tool, "PuddleJumpDelay", 0)) if getattr(tool, "PuddleJumpDelay", None) is not None else None
                else:
                    kerf = 1.5
                    end_delay = 0
                    thc_enable = None
                    cut_volts = None
                    cut_amps = None
                    pj_height = None
                    pj_delay = None

                # Fallback: document-level Plasma VarSet for kerf width
                kerf = self._get_plasma_varset_value("KerfWidth", kerf)

                # Get feed rate from tool controller (HorizFeed is stored in mm/s, convert to mm/min)
                tc = getattr(item, "ToolController", None)
                feed_rate = 1600  # default fallback
                if tc is not None:
                    try:
                        raw_value = tc.HorizFeed.Value
                        feed_rate = float(raw_value) * 60.0  # mm/s -> mm/min
                        Path.Log.debug(f"_inject_magic_comment: TC HorizFeed.Value={raw_value}, feed_rate={feed_rate}")
                    except (AttributeError, TypeError, ValueError) as e:
                        Path.Log.debug(f"_inject_magic_comment: Could not read HorizFeed from TC: {e}")
                else:
                    Path.Log.debug(f"_inject_magic_comment: TC is None for operation {item.Label}")

                # Get material thickness from job
                material_thickness = self._get_job_stock_thickness(self._job)

                # Get material name for type detection
                material_name = self._get_job_material_name(self._job)

                # Convert values to output units
                if self.values["OUTPUT_UNITS"] == OutputUnits.IMPERIAL:
                    kw = kerf / units_per_mm
                    ph = pierce_height / units_per_mm
                    ch = cut_height / units_per_mm
                    fr = feed_rate / units_per_mm
                    mt = material_thickness / units_per_mm
                else:
                    kw = kerf
                    ph = pierce_height
                    ch = cut_height
                    fr = feed_rate
                    mt = material_thickness

                # Pierce delay in seconds
                pierce_delay_sec = self.values["PIERCE_DELAY"] / 1000.0

                # THC state
                if thc_enable is not None:
                    th = int(thc_enable)
                else:
                    th = int(self.values["DEFAULT_THC"])

                # Material type code
                mc = None
                if self.values["INCLUDE_MC"]:
                    mc = self._get_material_type_code(material_name)

                # Build magic comment parts
                parts = [
                    "o=0",
                    "kw={:.{}f}".format(kw, precision),
                    "ph={:.{}f}".format(ph, precision),
                    "pd={:.{}f}".format(pierce_delay_sec, precision),
                    "ch={:.{}f}".format(ch, precision),
                    "fr={:.{}f}".format(fr, precision),
                    "mt={:.{}f}".format(mt, precision),
                    "th={}".format(th),
                    "cv={}".format(int(cut_volts) if cut_volts is not None else 99),
                    "pe={:.{}f}".format(end_delay, precision),
                    "jh={:.{}f}".format(
                        pj_height if pj_height is not None else 0, precision
                    ),
                    "jd={:.{}f}".format(
                        pj_delay if pj_delay is not None else 0, precision
                    ),
                ]

                # Conditionally include optional parameters
                if cut_amps is not None:
                    parts.append("ca={}".format(int(cut_amps)))

                if mc:
                    parts.append("mc={}".format(mc))

                if self.values["INCLUDE_NA"]:
                    safe_name = material_name.replace(",", "_").replace("(", "").replace(")", "")
                    parts.append("na={}".format(safe_name))

                magic_text = "(" + ",".join(parts) + ")"
                magic_cmd = Path.Command(magic_text)

                # Create hal_feed command to follow magic comment
                hal_feed_cmd = Path.Command("")
                hal_feed_cmd.addAnnotations({"allow_unsupported": "True", "hal_feed_text": "F#<_hal[plasmac.cut-feed-rate]>"})

                # Prepend magic comment and hal_feed to operation path
                new_commands = [magic_cmd, hal_feed_cmd] + list(item.Path.Commands)
                item.Path = Path.Path(new_commands)

    def _inject_torch_control(self, postables):
        """Handle torch ignition/extinguishment based on Z-axis movement.

        Injects M3 $0 S1 before cutting moves and M5 $0 after cutting ends,
        based on Z-axis position changes.
        """
        for section_name, sublist in postables:
            for item in sublist:
                if not hasattr(item, "Path") or not item.Path:
                    continue

                cut_height = self._get_operation_height(item, "FinalDepth", 0)
                # Use a small tolerance to account for tool compensation offsets
                tolerance = 0.01

                # Reset state for each operation
                new_commands = []
                self._torch_active = False
                self._last_z = cut_height + 5.0

                for cmd in item.Path.Commands:
                    # Skip magic comment commands (they have no name)
                    if cmd.Name == "":
                        new_commands.append(cmd)
                        continue

                    # Handle torch control based on Z movement
                    if "Z" not in cmd.Parameters:
                        new_commands.append(cmd)
                        continue

                    z_val = cmd.Parameters["Z"]

                    if not self._torch_active and self._last_z is not None:
                        # Ignite when Z moves to cut height or below (with tolerance)
                        if abs(z_val) <= abs(cut_height) + tolerance:
                            ignite_cmd = Path.Command("M3")
                            ignite_cmd.addAnnotations({"torch": "ignite"})
                            new_commands.append(ignite_cmd)
                            self._torch_active = True

                    elif self._torch_active and self._last_z is not None:
                        # Extinguish when Z moves above cut height (with tolerance)
                        if z_val > cut_height + tolerance:
                            extinguish_cmd = Path.Command("M5")
                            extinguish_cmd.addAnnotations({"torch": "extinguish"})
                            new_commands.append(extinguish_cmd)
                            self._torch_active = False

                    self._last_z = z_val
                    new_commands.append(cmd)

                item.Path = Path.Path(new_commands)

    def _calculate_statistics(self, postables):
        """Calculate cut statistics (pierce count and total cut length).

        Tracks pierce events (M3 $0 S1) and linear/arc move distances
        to produce a statistics section at the end of the program.
        """
        units_per_mm = self.values["UNITS_PER_MM"]
        self._pierce_count = 0
        self._cut_length = 0.0
        current_x = 0.0
        current_y = 0.0
        cutting = False

        for section_name, sublist in postables:
            for item in sublist:
                if not hasattr(item, "Path") or not item.Path:
                    continue

                for cmd in item.Path.Commands:
                    if cmd.Name == "M3" and cmd.Annotations.get("torch") == "ignite":
                        self._pierce_count += 1
                        cutting = True
                    elif cmd.Name == "M5" and cmd.Annotations.get("torch") == "extinguish":
                        cutting = False
                    elif cmd.Name == "G0":
                        # Rapid moves not counted in cut length
                        x = cmd.Parameters.get("X", current_x)
                        y = cmd.Parameters.get("Y", current_y)
                        if self.values["OUTPUT_UNITS"] == OutputUnits.IMPERIAL:
                            x = x * units_per_mm
                            y = y * units_per_mm
                        current_x = x
                        current_y = y
                    elif cmd.Name == "G1":
                        # Linear cutting move
                        if cutting:
                            x = cmd.Parameters.get("X", current_x)
                            y = cmd.Parameters.get("Y", current_y)
                            if self.values["OUTPUT_UNITS"] == OutputUnits.IMPERIAL:
                                x = x * units_per_mm
                                y = y * units_per_mm
                            dx = x - current_x
                            dy = y - current_y
                            self._cut_length += math.sqrt(dx * dx + dy * dy)
                            current_x = x
                            current_y = y
                    elif cmd.Name in ("G2", "G3"):
                        # Arc move - always count in cut length
                        x = cmd.Parameters.get("X", current_x)
                        y = cmd.Parameters.get("Y", current_y)
                        i = cmd.Parameters.get("I", 0)
                        j = cmd.Parameters.get("J", 0)

                        if self.values["OUTPUT_UNITS"] == OutputUnits.IMPERIAL:
                            x = x * units_per_mm
                            y = y * units_per_mm
                            i = i * units_per_mm
                            j = j * units_per_mm

                        radius = math.sqrt(i * i + j * j)
                        if radius > 0:
                            # Check for full circle (start == end point)
                            dx = x - current_x
                            dy = y - current_y
                            start_end_dist = math.sqrt(dx * dx + dy * dy)

                            if start_end_dist < 1e-6:
                                # Full circle
                                arc_length = 2.0 * math.pi * radius
                            else:
                                # Partial arc: angle from geometry
                                cos_theta = (i * (current_x + i - x) + j * (current_y + j - y)) / (radius * radius)
                                if cos_theta > 1.0:
                                    cos_theta = 1.0
                                elif cos_theta < -1.0:
                                    cos_theta = -1.0
                                angle = math.acos(cos_theta)
                                arc_length = radius * angle
                                # For G3 (CCW), if angle seems too small it might be a large arc
                                # Use cross product of radius vectors from center to start/end
                                # to determine arc direction
                                if cmd.Name == "G3" and angle < math.pi:
                                    cross = j * (x - current_x - i) - i * (y - current_y - j)
                                    if cross < 0:
                                        arc_length = radius * (2.0 * math.pi - angle)
                                # For G2 (CW), if angle seems too small it might be a large arc
                                elif cmd.Name == "G2" and angle < math.pi:
                                    cross = j * (x - current_x - i) - i * (y - current_y - j)
                                    if cross > 0:
                                        arc_length = radius * (2.0 * math.pi - angle)

                            self._cut_length += arc_length

                        current_x = x
                        current_y = y

    def _set_postamble(self):
        """Build and set the LinuxCNC-specific postamble with statistics."""
        Path.Log.debug("--- _set_postamble ---")
        units_per_mm = self.values["UNITS_PER_MM"]
        postamble = []

        # Statistics
        postamble.append(";")
        postamble.append("M159 P601 Q0 (Reset pierce mode to normal)")
        postamble.append(";begin statistics")
        if self._pierce_count > 0:
            postamble.append(" ;Pierces = {}".format(self._pierce_count))
            if self.values["OUTPUT_UNITS"] == OutputUnits.IMPERIAL:
                cut_len_inch = self._cut_length / units_per_mm
                postamble.append(
                    " ;   Cuts = {},    Length = {:.2f}\"".format(
                        self._pierce_count, cut_len_inch
                    )
                )
            else:
                postamble.append(
                    " ;   Cuts = {},    Length = {:.3f}mm".format(
                        self._pierce_count, self._cut_length
                    )
                )
        postamble.append(";end statistics")
        postamble.append(";")

        # Program end
        postamble.append("M30 (end program)")
        
        Path.Log.debug(f"--- POSTAMBLE = {self.values['POSTAMBLE']}")

        self.values["POSTAMBLE"] += "\n".join(postamble)

    def _expand_tool_change(self, postables):
        """Strip M6 and M06 commands from postable paths when tool changes are suppressed.

        When TOOL_CHANGE is empty (default), M6 commands are removed from the G-code
        output. The base class _expand_pre_item() adds a '(Tool change suppressed: M6 Tn)'
        comment before each tool controller item for visibility.
        """
        if self.values["TOOL_CHANGE"]:
            return  # no suppress needed

        def strip_m6(section_name: str, item, section_state: dict):
            if item.Path:
                new_commands = [
                    c for c in item.Path.Commands if c.Name not in ("M6", "M06")
                ]
                if len(new_commands) != len(item.Path.Commands):
                    item.Path = Path.Path(new_commands)
            return None, None

        self._edit_item_list(postables, strip_m6)

    def _convert_tool_change(self, command: Path.Command) -> str:
        """Convert M6 tool change to Monokrom format: Tx M6 (tool number first).

        FreeCAD defaults to M6 Tx; Monokrom expects Tx M6.
        """
        tool_num = command.Parameters.get("T")
        if tool_num is None:
            Path.Log.warning("MonokromPlasma: M6 command without tool number")
            return ""
        return "T{} M6".format(int(tool_num))

    def _convert_spindle_command(self, command: Path.Command) -> str:
        """Convert spindle commands to Monokrom-specific torch commands.

        Outputs M3 $0 S1 for torch ignite and M5 $0 for torch extinguish.
        """
        if command.Annotations.get("torch") == "ignite":
            return "M3 $0 S1  (plasma start)"
        elif command.Annotations.get("torch") == "extinguish":
            return "M5 $0  (plasma end)"
        # Suppress original CAM spindle commands — we manage torch ourselves
        return ""

    def _convert_generic_command(self, command: Path.Command) -> str:
        """Handle commands with raw_output annotation (LinuxCNC-specific syntax)."""
        raw = command.Annotations.get("hal_feed_text")
        if raw:
            return raw
        return super()._convert_generic_command(command)

    def _get_plasma_varset_value(self, name: str, default: float) -> float:
        """Look up a value from the document-level Plasma VarSet.

        Searches self._job.Document for an App::VarSet named "Plasma" and
        returns the requested variable's value, or the provided default
        if the VarSet or variable does not exist.

        Args:
            name: The variable name to look up (e.g. "CutHeight", "KerfWidth").
            default: Fallback value if the VarSet or variable is not found.

        Returns:
            The variable's float value, or default.
        """
        if self._job is None:
            return default
        doc = getattr(self._job, "Document", None)
        if doc is None:
            return default
        for obj in doc.Objects:
            if obj.Label == "Plasma" and "VarSet" in obj.TypeId:
                value = getattr(obj, name, None)
                if value is not None:
                    return float(value)
        return default

    def _get_material_type_code(self, material_name):
        """Map a FreeCAD material name to a Monokrom material type code.

        Uses a case-insensitive lookup against a predefined mapping.
        Falls back to the default_material_code property if no match found.
        """
        if not material_name or material_name == "Unknown":
            return self.values["DEFAULT_MATERIAL_CODE"]

        name_lower = material_name.lower().strip()

        # Direct lookup
        if name_lower in MATERIAL_TYPE_MAP:
            return MATERIAL_TYPE_MAP[name_lower]

        # Partial match - check if any key is a whole word in the material name
        for key, code in MATERIAL_TYPE_MAP.items():
            if re.search(rf'\b{re.escape(key)}\b', name_lower):
                return code

        # No match found - return default
        return self.values["DEFAULT_MATERIAL_CODE"]

    def _get_operation_height(self, item, height_type, default):
        """Get operation height (StartDepth/FinalDepth) from path object.

        Fallback order:
        1. Direct property on the operation (item.StartDepth / item.FinalDepth)
        2. Property on the operation's Base (item.Base.StartDepth / item.Base.FinalDepth)
        3. Property on the operation's proxy (item.Proxy.StartDepth / item.Proxy.FinalDepth)
        4. Plasma VarSet variable (PierceHeight for StartDepth, CutHeight for FinalDepth)
        """
        try:
            if hasattr(item, height_type):
                value = getattr(item, height_type)
                if value is not None and value > 0:
                    return float(value)
            elif hasattr(item, "Base") and hasattr(item.Base, height_type):
                value = getattr(item.Base, height_type)
                if value is not None and value > 0:
                    return float(value)
            else:
                proxy = getattr(item, "Proxy", None)
                if proxy and hasattr(proxy, height_type):
                    value = getattr(proxy, height_type)
                    if value is not None and value > 0:
                        return float(value)
        except (AttributeError, TypeError, ValueError) as e:
            Path.Log.debug(f"MonokromPlasma: Could not get {height_type}: {e}")

        # Fallback 4: Document-level Plasma VarSet
        # Map operation height types to Plasma VarSet variable names
        plasma_var_map = {
            "StartDepth": "PierceHeight",
            "FinalDepth": "CutHeight",
        }
        plasma_name = plasma_var_map.get(height_type)
        if plasma_name:
            return self._get_plasma_varset_value(plasma_name, default)
        return default

    def _get_job_stock_thickness(self, job):
        """Get material thickness from job stock, with fallback.

        Fallback order:
        1. job.Stock.Thickness
        2. Document-level Plasma VarSet variable "MaterialThickness"
        3. Default value of 8.0
        """
        if job is None:
            return 8.0
        if hasattr(job, "Stock") and hasattr(job.Stock, "Thickness"):
            return float(job.Stock.Thickness)
        # Fallback: document-level Plasma VarSet
        return self._get_plasma_varset_value("MaterialThickness", 8.0)

    def _get_job_material_name(self, job):
        """Get material name from job, checking Material.Name then Stock.Material."""
        if job is None:
            return "Unknown"
        if hasattr(job, "Material") and hasattr(job.Material, "Name"):
            return str(job.Material.Name)
        if hasattr(job, "Stock") and hasattr(job.Stock, "Material"):
            return str(job.Stock.Material)
        return "Unknown"

    def get_sanity_checks(self, job):
        """Monokrom-specific sanity checks."""
        Path.Log.track("MonokromPlasma.get_sanity_checks() called")
        squawks = []

        # Check pierce delay vs material thickness (amperage-aware)
        # Formula: max(MIN_MS, BASE_MS_PER_MM * thickness / (amps / REF_AMPS))
        # Higher amperage = shorter delay needed (inverse relationship observed
        # in Monokrom process database). Falls back to thickness-only if
        # CutAmps is unavailable.
        pierce_delay = self.values.get("PIERCE_DELAY", 300)
        material_thickness = self._get_job_stock_thickness(job)

        # Get CutAmps from the first operation's tool, if available
        cut_amps = None
        for op in getattr(getattr(job, "Operations", None), "Group", []):
            tool = getattr(op, "Tool", None)
            if tool is not None:
                cut_amps = getattr(tool, "CutAmps", None)
                break

        # Calculate recommended delay using amperage-aware formula
        if cut_amps is not None and cut_amps > 0:
            capped_amps = min(float(cut_amps), PIERCE_DELAY_MAX_AMPS)
            ratio = capped_amps / PIERCE_DELAY_REFERENCE_AMPS
            recommended_delay = max(
                PIERCE_DELAY_MIN_MS,
                int(PIERCE_DELAY_BASE_MS_PER_MM * material_thickness / ratio)
            )
        else:
            # Fallback when CutAmps unavailable: thickness-only formula
            recommended_delay = max(
                PIERCE_DELAY_MIN_MS,
                int(PIERCE_DELAY_BASE_MS_PER_MM * material_thickness)
            )

        if pierce_delay < recommended_delay:
            squawks.append(
                self._create_squawk(
                    "NOTE",
                    f"Pierce delay ({pierce_delay}ms) may be short for "
                    f"{material_thickness:.1f}mm material. Consider: {recommended_delay}ms",
                )
            )

        # Check material type mapping
        material_name = self._get_job_material_name(job)

        if self.values["INCLUDE_MC"]:
            code = self._get_material_type_code(material_name)
            if code == self.values["DEFAULT_MATERIAL_CODE"] and material_name != "Unknown":
                squawks.append(
                    self._create_squawk(
                        "NOTE",
                        f"Material '{material_name}' not recognized - using default "
                        f"material code '{code}'. "
                        f"Recognized: ms (steel), ss (stainless), al (aluminium), "
                        f"cp (copper), br (brass)",
                    )
                )

        Path.Log.track(f"MonokromPlasma.get_sanity_checks() returning {len(squawks)} squawks")
        return squawks

    @property
    def tooltip(self):
        return (
            "This is a postprocessor file for the CAM workbench.\n"
            "It is used to take a pseudo-gcode fragment from a CAM object\n"
            "and output G-code suitable for Monokrom Plasma on LinuxCNC.\n\n"
            "Features:\n"
            "  - Magic comment (o=0,...) with cutting parameters once per job\n"
            "  - HAL feed rate reference (F#<_hal[plasmac.cut-feed-rate]>)\n"
            "  - Torch control (M3 $0 S1 / M5 $0)\n"
            "  - Material type detection from FreeCAD material name\n"
            "  - Statistics (pierces, cut length)\n"
            "  - Metric and inch support\n"
            "  - Configurable line numbers\n"
            "  - Z-axis suppression for plasma cutting (with operation-level exceptions)"
        )


# Class aliases for PostProcessorFactory
Monokrom_Plasma = MonokromPlasma
Monokromplasma = MonokromPlasma
