import sys
import os

try:
    import FreeCAD as App
    import Path
    from Path.Post.Processor import PostProcessorFactory
    print("✅ Success! Core engines and PathPost module linked flawlessly.")
except ImportError as e:
    print(f"❌ Core configuration failure: {e}")
    sys.exit(1)


def run_post_test():
    doc_path = "./test1_23_6.FCStd"
    if not os.path.exists(doc_path):
        print(f"⚠️ Fixture missing. Place a test file at: {doc_path}")
        return

    doc = App.openDocument(doc_path)
    job = doc.getObject("Job")

    if not job:
        print("❌ Error: Could not locate a target 'Job' container in file.")
        return

    operations = job.Operations.Group
    print(f"Processing toolpaths for job: {job.Label}...")
    print(f"Operations: {[op.Label for op in operations]}")

    # Get the post processor
    post = PostProcessorFactory.get_post_processor(job, "monokrom_plasma")
    if post is None or hasattr(post, "Error"):
        print(f"❌ Error: Could not load monokrom_plasma post processor")
        return

    post.reinitialize()
    job.PostProcessorArgs = "--no-show-editor"

    # Run the full export pipeline (export2 includes _expand_postprocessor_commands)
    sections = post.export2()
    if sections is None:
        print("❌ Error: export() returned None")
        return

    # Write output
    output_file = "./output.nc"
    with open(output_file, "w") as f:
        for section_name, gcode in sections:
            f.write(gcode)
            f.write("\n")

    print(f"🚀 G-code successfully saved to {output_file}")
    print(f"   {len(sections)} section(s) generated")


if __name__ == "__main__":
    run_post_test()
