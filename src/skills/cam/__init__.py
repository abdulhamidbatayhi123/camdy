"""CAM skills — pure routines that emit toolpath descriptions and G-code stubs.

Each module exports:
    InputModel  : pydantic.BaseModel
    OutputModel : pydantic.BaseModel
    run(input)  : OutputModel

These do NOT call LLMs. They are deterministic engineering routines used by
the CAMBuilder agent. Final G-code post-processing is handled by
src/cam/gcode.py — these skills only produce toolpath JSON + parameters.
"""
