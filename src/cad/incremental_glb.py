"""Camdy v2 — Incremental GLB exporter for the hologram viewport + accuracy harness."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np
import trimesh
from shapely.geometry import Polygon


logger = logging.getLogger(__name__)


@dataclass
class BuildAccumulator:
    meshes: list = field(default_factory=list)
    solid: Optional[trimesh.Trimesh] = None
    use_csg: bool = False

    def add(self, mesh):
        if mesh is None or getattr(mesh, "is_empty", False):
            return
        if self.use_csg:
            try:
                if self.solid is None:
                    self.solid = mesh
                else:
                    self.solid = self.solid.union(mesh)
                return
            except Exception:
                pass
        self.meshes.append(mesh)

    def subtract(self, mesh):
        if mesh is None or getattr(mesh, "is_empty", False):
            return
        if self.use_csg and self.solid is not None:
            try:
                self.solid = self.solid.difference(mesh)
                return
            except Exception:
                pass
        rgba = np.tile([12, 12, 18, 220], (len(mesh.vertices), 1)).astype(np.uint8)
        mesh.visual = trimesh.visual.ColorVisuals(mesh, vertex_colors=rgba)
        self.meshes.append(mesh)

    def candidate_mesh(self):
        if self.use_csg and self.solid is not None:
            return self.solid
        if not self.meshes:
            return None
        return trimesh.util.concatenate(self.meshes)

    def snapshot_glb(self) -> bytes:
        if self.use_csg and self.solid is not None:
            scene = trimesh.Scene()
            scene.add_geometry(self.solid, node_name="solid")
            return scene.export(file_type="glb")
        if not self.meshes:
            return _empty_glb()
        scene = trimesh.Scene()
        for i, m in enumerate(self.meshes):
            scene.add_geometry(m, node_name=f"op_{i:03d}")
        return scene.export(file_type="glb")


def export_op_glb(op, accumulator, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    op_type = op.get("op_type", "extrude")
    try:
        if op_type == "sketch":
            mesh = _mesh_for_sketch(op)
            if mesh is not None:
                accumulator.add(mesh)
        elif op_type == "extrude":
            accumulator.add(_mesh_for_extrude(op))
        elif op_type == "revolve":
            accumulator.add(_mesh_for_revolve(op))
        elif op_type == "pattern_circular":
            accumulator.add(_mesh_for_pattern_circular(op))
        elif op_type == "pattern_linear":
            accumulator.add(_mesh_for_pattern_linear(op))
        elif op_type in ("hole", "bool_subtract"):
            accumulator.subtract(_mesh_for_hole(op))
        elif op_type in ("fillet", "chamfer"):
            pass
        elif op_type == "shell":
            accumulator.add(_mesh_for_shell(op))
        else:
            accumulator.add(_mesh_for_extrude(op))
    except Exception as exc:
        logger.warning("[incremental_glb] op %s failed: %s", op.get("op_id"), exc)
    glb = accumulator.snapshot_glb()
    out = out_dir / f"{op.get('op_id', 'op_unknown')}.glb"
    out.write_bytes(glb)
    return out


def _mesh_for_sketch(op):
    profile = op.get("profile")
    if not profile or len(profile) < 3:
        return None
    try:
        polygon = _polygon_from_profile(profile)
        mesh = trimesh.creation.extrude_polygon(polygon, height=0.4)
    except Exception:
        return None
    rgba = np.tile([0, 255, 195, 200], (len(mesh.vertices), 1)).astype(np.uint8)
    mesh.visual = trimesh.visual.ColorVisuals(mesh, vertex_colors=rgba)
    return mesh


def _mesh_for_extrude(op):
    """Dispatch on the optional ``shape`` keyword for skill-specific shapes."""
    shape = op.get("shape")
    if shape == "cylinder":
        radius = float(op.get("radius_mm", 20.0))
        height = float(op.get("height_mm", 10.0))
        z_offset = float(op.get("z_offset_mm", 0.0))
        mesh = trimesh.creation.cylinder(radius=radius, height=height, sections=128)
        mesh.apply_translation([0, 0, height / 2 + z_offset])
        return _apply_default_color(mesh)
    if shape == "hex_prism":
        af = float(op.get("af_mm", 13.0))
        height = float(op.get("height_mm", 5.0))
        r = af / math.sqrt(3)  # circumradius
        pts = [
            [r * math.cos(math.pi / 3 * i), r * math.sin(math.pi / 3 * i)]
            for i in range(6)
        ]
        polygon = Polygon(pts)
        mesh = trimesh.creation.extrude_polygon(polygon, height=height)
        mesh.apply_translation([0, 0, 0])
        return _apply_default_color(mesh)
    if shape == "box":
        L = float(op.get("length_mm", op.get("size_mm", 40.0)))
        W = float(op.get("width_mm", op.get("size_mm", 40.0)))
        H = float(op.get("height_mm", op.get("size_mm", 10.0)))
        mesh = trimesh.creation.box(extents=[L, W, H])
        mesh.apply_translation([0, 0, H / 2])
        return _apply_default_color(mesh)
    if shape == "fin_array":
        count = int(op.get("count", 6))
        ft = float(op.get("fin_thickness_mm", 2.0))
        fh = float(op.get("fin_height_mm", 19.0))
        bL = float(op.get("base_length_mm", 40.0))
        bW = float(op.get("base_width_mm", 40.0))
        bH = float(op.get("base_height_mm", 6.0))
        spacing = bL / count
        start = -bL / 2 + spacing / 2
        fins = []
        for i in range(count):
            fin = trimesh.creation.box(extents=[ft, bW, fh])
            fin.apply_translation([start + i * spacing, 0, bH + fh / 2])
            fins.append(fin)
        mesh = trimesh.util.concatenate(fins)
        return _apply_default_color(mesh)
    if shape == "corner_bosses":
        d = float(op.get("diameter_mm", 5.0))
        L = float(op.get("length_mm", 60.0))
        W = float(op.get("width_mm", 40.0))
        H = float(op.get("height_mm", 25.0))
        wall = float(op.get("wall_mm", 2.0))
        bosses = []
        for sx in (-1, 1):
            for sy in (-1, 1):
                b = trimesh.creation.cylinder(
                    radius=d / 2, height=H - wall, sections=24
                )
                b.apply_translation([
                    sx * (L / 2 - wall - 3),
                    sy * (W / 2 - wall - 3),
                    wall + (H - wall) / 2,
                ])
                bosses.append(b)
        mesh = trimesh.util.concatenate(bosses)
        return _apply_default_color(mesh)

    # Default: profile-based extrusion
    profile = op.get("profile")
    distance = float(op.get("distance_mm", op.get("face_width_mm", 10.0)))
    if profile and len(profile) >= 3:
        polygon = _polygon_from_profile(profile)
        mesh = trimesh.creation.extrude_polygon(polygon, height=distance)
    else:
        mesh = trimesh.creation.box(extents=[40, 40, distance])
        mesh.apply_translation([0, 0, distance / 2])
    return _apply_default_color(mesh)


def _mesh_for_revolve(op):
    radius = float(op.get("radius_mm", 20.0))
    height = float(op.get("height_mm", 10.0))
    mesh = trimesh.creation.cylinder(radius=radius, height=height, sections=64)
    mesh.apply_translation([0, 0, height / 2])
    return _apply_default_color(mesh)


def _mesh_for_pattern_circular(op):
    outer_r = float(op.get("outer_radius_mm", 22.0))
    height = float(op.get("height_mm", 10.0))
    outer = trimesh.creation.cylinder(radius=outer_r, height=height, sections=96)
    outer.apply_translation([0, 0, height / 2])
    return _apply_default_color(outer)


def _mesh_for_pattern_linear(op):
    spacing = float(op.get("spacing_mm", 10.0))
    count = int(op.get("count", 4))
    base = trimesh.creation.box(extents=[5, 5, 5])
    base.apply_translation([0, 0, 2.5])
    parts = []
    for i in range(count):
        m = base.copy()
        m.apply_translation([i * spacing, 0, 0])
        parts.append(m)
    return _apply_default_color(trimesh.util.concatenate(parts))


def _mesh_for_hole(op):
    """Subtractive cutter dispatcher (kind-driven)."""
    kind = op.get("subtract_kind")
    if kind == "tooth_pattern":
        teeth = int(op.get("teeth", 20))
        outer_r = float(op.get("outer_radius_mm", 22.0))
        root_r = float(op.get("root_radius_mm", 18.0))
        tooth_t = float(op.get("tooth_thickness_mm", 3.0))
        height = float(op.get("height_mm", 10.0))
        gap_h = (outer_r - root_r)
        gap_w = tooth_t * 0.45 * 2
        cutters = []
        for i in range(teeth):
            theta = 2 * math.pi * i / teeth
            box = trimesh.creation.box(extents=[gap_w, gap_h, height + 0.4])
            box.apply_translation([0, root_r + gap_h / 2, height / 2])
            box.apply_transform(trimesh.transformations.rotation_matrix(theta, [0, 0, 1]))
            cutters.append(box)
        return trimesh.util.concatenate(cutters)
    if kind == "axial_slot":
        sw = float(op.get("slot_width_mm", 4.0))
        sd = float(op.get("slot_depth_mm", 3.0))
        sl = float(op.get("slot_length_mm", 30.0))
        sR = float(op.get("shaft_radius_mm", 10.0))
        sL = float(op.get("shaft_length_mm", 80.0))
        cutter = trimesh.creation.box(extents=[sw, sd + 2, sl])
        cutter.apply_translation([0, sR - sd / 2, sL - sl / 2 - 5])
        return cutter
    if kind == "polar_hole_pattern":
        count = int(op.get("count", 4))
        pcd_r = float(op.get("pcd_radius_mm", 30.0))
        d = float(op.get("diameter_mm", 6.0))
        depth = float(op.get("depth_mm", 8.0))
        cutters = []
        for i in range(count):
            theta = 2 * math.pi * i / count + math.pi / count
            cyl = trimesh.creation.cylinder(radius=d / 2, height=depth + 2, sections=32)
            cyl.apply_translation([pcd_r * math.cos(theta), pcd_r * math.sin(theta), depth / 2])
            cutters.append(cyl)
        return trimesh.util.concatenate(cutters)
    if kind == "circular_flutes":
        count = int(op.get("count", 18))
        outer_r = float(op.get("outer_radius_mm", 15.0))
        depth = float(op.get("flute_depth_mm", 1.2))
        height = float(op.get("height_mm", 20.0))
        cutters = []
        for i in range(count):
            theta = 2 * math.pi * i / count
            flute = trimesh.creation.cylinder(
                radius=depth / 2, height=height + 1, sections=16,
            )
            flute.apply_translation([
                (outer_r - depth / 2) * math.cos(theta),
                (outer_r - depth / 2) * math.sin(theta),
                height / 2,
            ])
            cutters.append(flute)
        return trimesh.util.concatenate(cutters)
    if kind == "face_pockets_xyz":
        s = float(op.get("size_mm", 20.0))
        pw = float(op.get("pocket_width_mm", 3.0))
        pd = float(op.get("pocket_depth_mm", 0.6))
        pockets = []
        p = trimesh.creation.box(extents=[pd + 0.4, pw, pw])
        p.apply_translation([s / 2 - pd / 2, 0, s / 2])
        pockets.append(p)
        p = trimesh.creation.box(extents=[pw, pd + 0.4, pw])
        p.apply_translation([0, s / 2 - pd / 2, s / 2])
        pockets.append(p)
        p = trimesh.creation.box(extents=[pw, pw, pd + 0.4])
        p.apply_translation([0, 0, s - pd / 2])
        pockets.append(p)
        return trimesh.util.concatenate(pockets)
    if kind == "inner_cavity":
        L = float(op.get("length_mm", 60.0))
        W = float(op.get("width_mm", 40.0))
        H = float(op.get("height_mm", 25.0))
        wall = float(op.get("wall_mm", 2.0))
        cavity = trimesh.creation.box(extents=[L - 2 * wall, W - 2 * wall, H - wall + 0.4])
        cavity.apply_translation([0, 0, wall + (H - wall) / 2])
        return cavity
    if kind == "mounting_holes_2":
        d = float(op.get("diameter_mm", 3.0))
        depth = float(op.get("depth_mm", 6.0))
        bL = float(op.get("base_length_mm", 40.0))
        cutters = []
        for sx in (-1, 1):
            cyl = trimesh.creation.cylinder(radius=d / 2, height=depth + 2, sections=24)
            cyl.apply_translation([sx * (bL / 2 - 5), 0, depth / 2])
            cutters.append(cyl)
        return trimesh.util.concatenate(cutters)
    if kind == "bracket_pocket":
        a = float(op.get("leg_a_length_mm", 60.0))
        t = float(op.get("thickness_mm", 5.0))
        w = float(op.get("width_mm", 30.0))
        pocket = trimesh.creation.box(extents=[a * 0.6, t * 1.2, w * 0.6])
        pocket.apply_translation([a / 2, t / 2, w / 2])
        return pocket
    if kind == "bracket_holes_leg_a":
        a = float(op.get("leg_a_length_mm", 60.0))
        t = float(op.get("thickness_mm", 5.0))
        w = float(op.get("width_mm", 30.0))
        d = float(op.get("hole_diameter_mm", 6.0))
        count = int(op.get("count", 2))
        cutters = []
        for i in range(1, count + 1):
            x = a * i / (count + 1)
            cyl = trimesh.creation.cylinder(radius=d / 2, height=t * 4, sections=24)
            cyl.apply_translation([x, t / 2, w / 2])
            cutters.append(cyl)
        return trimesh.util.concatenate(cutters)
    if kind == "bracket_holes_leg_b":
        b = float(op.get("leg_b_length_mm", 80.0))
        t = float(op.get("thickness_mm", 5.0))
        w = float(op.get("width_mm", 30.0))
        d = float(op.get("hole_diameter_mm", 6.0))
        count = int(op.get("count", 2))
        cutters = []
        for i in range(1, count + 1):
            y = b * i / (count + 1)
            cyl = trimesh.creation.cylinder(radius=d / 2, height=t * 4, sections=24)
            cyl.apply_transform(trimesh.transformations.rotation_matrix(1.5707963, [0, 1, 0]))
            cyl.apply_translation([t / 2, y, w / 2])
            cutters.append(cyl)
        return trimesh.util.concatenate(cutters)
    diameter = float(op.get("diameter_mm", 8.0))
    depth = float(op.get("depth_mm", 12.0))
    mesh = trimesh.creation.cylinder(radius=diameter / 2, height=depth + 2, sections=48)
    mesh.apply_translation([0, 0, depth / 2])
    return mesh

def _mesh_for_shell(op):
    size = float(op.get("size_mm", 30.0))
    return _apply_default_color(trimesh.creation.box(extents=[size, size, size]))


def _polygon_from_profile(profile):
    pts = [tuple(p) for p in profile]
    if len(pts) >= 2 and pts[0] == pts[-1]:
        pts = pts[:-1]
    poly = Polygon(pts)
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty or poly.area < 1e-6:
        poly = Polygon([(-1, -1), (1, -1), (1, 1), (-1, 1)])
    return poly


def _apply_default_color(mesh):
    rgba = np.tile([180, 230, 220, 230], (len(mesh.vertices), 1)).astype(np.uint8)
    mesh.visual = trimesh.visual.ColorVisuals(mesh, vertex_colors=rgba)
    return mesh


def _empty_glb() -> bytes:
    scene = trimesh.Scene()
    sentinel = trimesh.creation.box(extents=[0.1, 0.1, 0.1])
    rgba = np.tile([0, 0, 0, 0], (len(sentinel.vertices), 1)).astype(np.uint8)
    sentinel.visual = trimesh.visual.ColorVisuals(sentinel, vertex_colors=rgba)
    scene.add_geometry(sentinel, node_name="sentinel")
    return scene.export(file_type="glb")
