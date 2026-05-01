"""Quick end-to-end pipeline test with a simple part.

Uses reduced settings (1 candidate, 1 iteration) for a fast test.
"""
import json
import logging
import os
import sys

# Set up logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")

# Override settings for a fast test
os.environ["NUM_CANDIDATES"] = "1"
os.environ["MAX_ITERATIONS"] = "1"
os.environ["MAX_CAM_ITERATIONS"] = "1"

from src.config import get_settings
from src.orchestrator import Orchestrator, RunEvent

def on_event(event: RunEvent):
    print(f"  [{event.stage}] {event.message}")

def main():
    print("=" * 60)
    print("CAD-CAM PIPELINE — END-TO-END TEST")
    print("=" * 60)
    
    # Simple test prompt
    prompt = "Create a simple rectangular plate: 50mm long, 30mm wide, 5mm thick, with a 6mm hole in the center"
    
    print(f"\nPrompt: {prompt}\n")
    
    orchestrator = Orchestrator(event_callback=on_event)
    result = orchestrator.run(prompt, run_id="test_001")
    
    print("\n" + "=" * 60)
    print(f"SUCCESS: {result.success}")
    print(f"CAD iterations: {result.total_cad_iterations}")
    print(f"CAM iterations: {result.total_cam_iterations}")
    print(f"Time: {result.total_time_seconds:.1f}s")
    
    if result.design_brief:
        print(f"Part: {result.design_brief.part_name}")
        print(f"Params: {len(result.design_brief.geometric_parameters)}")
    
    if result.best_candidate:
        print(f"Best candidate: {result.best_candidate.strategy_name}")
        if result.best_candidate.geometry_stats:
            gs = result.best_candidate.geometry_stats
            print(f"Geometry: {gs.bounding_box_x:.1f} x {gs.bounding_box_y:.1f} x {gs.bounding_box_z:.1f} mm")
    
    if result.output_files:
        print(f"Output files: {list(result.output_files.keys())}")
    
    if result.gcode:
        lines = result.gcode.strip().split("\n")
        print(f"G-code: {len(lines)} lines")
    
    if result.error:
        print(f"ERROR: {result.error}")
    
    print("=" * 60)
    return 0 if result.success else 1

if __name__ == "__main__":
    sys.exit(main())
