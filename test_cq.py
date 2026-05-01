import cadquery as cq
import math

def make_spur_gear(teeth=30, module=1, pressure_angle=20, face_width=10, bore=8):
    # Pitch diameter
    pitch_diameter = teeth * module
    # Base circle diameter
    base_diameter = pitch_diameter * math.cos(math.radians(pressure_angle))
    # Addendum and Dedendum
    addendum = module
    dedendum = 1.25 * module
    # Outer diameter
    outer_diameter = pitch_diameter + 2 * addendum
    # Root diameter
    root_diameter = pitch_diameter - 2 * dedendum
    
    # Simple cylinder for now to test environment
    result = cq.Workplane("XY").circle(outer_diameter/2).extrude(face_width)
    result = result.faces(">Z").workplane().hole(bore)
    return result

result = make_spur_gear()
print("Success")
