#!/home/james/freecad_env/usr/bin/python
import sys
import os

# Add FreeCAD environment to path (must come before FreeCAD imports)
FC_ENV = os.path.expanduser("~/freecad_env")
sys.path.insert(0, os.path.join(FC_ENV, "usr", "Mod"))
sys.path.insert(0, os.path.join(FC_ENV, "usr", "lib"))
sys.path.insert(0, os.path.join(FC_ENV, "usr", "lib", "python3.11"))
sys.path.insert(0, os.path.join(FC_ENV, "usr", "lib", "python3.11", "lib-dynload"))

try:
    import FreeCAD as App
    import Path  # noqa: F401  # Required for FreeCAD Path workbench bootstrap
    from Path.Post.Processor import PostProcessorFactory
    print("✅ Success! Core engines and PathPost module linked flawlessly.")
except ImportError as e:
    print(f"❌ Core configuration failure: {e}")
    sys.exit(1)


def run_test(fcstd_path, output_path, overrides=None):
    import json

    if not os.path.exists(fcstd_path):
        print(f"⚠️ Fixture missing: {fcstd_path}")
        return False

    doc = App.openDocument(fcstd_path)
    job = doc.getObject("Job")

    if not job:
        print("❌ Error: Could not locate a target 'Job' container in file.")
        return False

    operations = job.Operations.Group
    print(f"Processing toolpaths for job: {job.Label}...")
    print(f"Operations: {[op.Label for op in operations]}")

    if overrides:
        job.PostProcessorPropertyOverrides = json.dumps(overrides)
        print(f"   Overrides: {overrides}")

    post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
    if post is None or hasattr(post, "Error"):
        print("❌ Error: Could not load monokrom_plasma post processor")
        return False

    post.reinitialize()
    job.PostProcessorArgs = "--no-show-editor"

    sections = post.export2()
    if sections is None:
        print("❌ Error: export() returned None")
        return False

    with open(output_path, "w") as f:
        for section_name, gcode in sections:
            f.write(gcode)
            f.write("\n")

    print(f"🚀 G-code saved to {output_path}")
    print(f"   {len(sections)} section(s) generated")
    return True


if __name__ == "__main__":
    print("=" * 60)
    print("Test 1: Default (suppress tool change, inject magic comment)")
    print("=" * 60)
    success1 = run_test("./test1_23_6.FCStd", "./output_default.nc")

    print()
    print("=" * 60)
    print("Test 2: Tx M6 format (no magic comment, tool change output)")
    print("=" * 60)
    success2 = run_test("./test1_23_6_Tx_M6.FCStd", "./output_tx_m6.nc", {"tool_change": True})

    print()
    if success1 and success2:
        print("✅ All tests passed!")
    else:
        print("❌ One or more tests failed")
        sys.exit(1)
