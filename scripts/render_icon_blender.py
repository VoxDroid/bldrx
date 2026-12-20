"""Render the bldrx v1.0.0 2D-with-outlines project icon in Blender 3.4.1 headless."""

from __future__ import annotations

import math
from pathlib import Path

import bpy
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
LOGO_DIR = ROOT / "assets" / "logo"
DOCS_ICONS = ROOT / "docs" / "assets" / "icons"
LOGO_DIR.mkdir(parents=True, exist_ok=True)
DOCS_ICONS.mkdir(parents=True, exist_ok=True)


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_linear_rgba(hex_str: str) -> tuple[float, float, float, float]:
    h = hex_str.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    return (srgb_to_linear(r), srgb_to_linear(g), srgb_to_linear(b), 1.0)


def make_flat_material(name: str, hex_color: str) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()
    out = nodes.new(type="ShaderNodeOutputMaterial")
    em = nodes.new(type="ShaderNodeEmission")
    em.inputs["Color"].default_value = hex_to_linear_rgba(hex_color)
    em.inputs["Strength"].default_value = 1.0
    links.new(em.outputs["Emission"], out.inputs["Surface"])
    return mat


def rounded_rect_pts(
    cx: float, cy: float, w: float, h: float, r: float, segs: int = 8
) -> list[tuple[float, float]]:
    hw, hh = w / 2.0, h / 2.0
    r = min(r, hw, hh)
    corners = [
        (cx + hw - r, cy + hh - r, 0.0, math.pi / 2),
        (cx - hw + r, cy + hh - r, math.pi / 2, math.pi),
        (cx - hw + r, cy - hh + r, math.pi, 3 * math.pi / 2),
        (cx + hw - r, cy - hh + r, 3 * math.pi / 2, 2 * math.pi),
    ]
    pts: list[tuple[float, float]] = []
    for ox, oy, a0, a1 in corners:
        for i in range(segs + 1):
            ang = a0 + (a1 - a0) * (i / segs)
            pts.append((ox + r * math.cos(ang), oy + r * math.sin(ang)))
    return pts


def chamfer_rect_pts(
    cx: float, cy: float, w: float, h: float, c: float
) -> list[tuple[float, float]]:
    hw, hh = w / 2.0, h / 2.0
    return [
        (cx - hw + c, cy + hh),
        (cx + hw - c, cy + hh),
        (cx + hw, cy + hh - c),
        (cx + hw, cy - hh + c),
        (cx + hw - c, cy - hh),
        (cx - hw + c, cy - hh),
        (cx - hw, cy - hh + c),
        (cx - hw, cy + hh - c),
    ]


def circle_pts(cx: float, cy: float, r: float, segs: int = 32) -> list[tuple[float, float]]:
    return [
        (cx + r * math.cos(2 * math.pi * i / segs), cy + r * math.sin(2 * math.pi * i / segs))
        for i in range(segs)
    ]


def add_2d_polygon(name: str, pts: list[tuple[float, float]], z: float, hex_color: str) -> None:
    mesh = bpy.data.meshes.new(name)
    verts = [(x, y, z) for x, y in pts]
    faces = [list(range(len(verts)))]
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(make_flat_material(f"mat_{name}", hex_color))


def _configure_scene(resolution: int = 1024) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.resolution_x = resolution
    scene.render.resolution_y = resolution
    scene.render.resolution_percentage = 100
    scene.display_settings.display_device = "sRGB"
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0

    cam_data = bpy.data.cameras.new("OrthoCam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = 2.0
    cam_obj = bpy.data.objects.new("OrthoCam", cam_data)
    bpy.context.collection.objects.link(cam_obj)
    cam_obj.location = (0.0, 0.0, 5.0)
    scene.camera = cam_obj


def build_scene(*, simplified: bool = False) -> list[tuple[str, list[tuple[float, float]], str]]:
    _configure_scene(resolution=256 if simplified else 1024)

    # Deterministic 2D layered shapes with bold dark outlines (#0F172A)
    # Coordinate space: [-1.0, 1.0] x [-1.0, 1.0]
    # Flush alignment: scaffold_outline right edge = 0.58; cart_outline right edge = 0.58
    layers: list[tuple[str, list[tuple[float, float]], str]] = [
        # 1. Outer bold dark outline hull (rounded squircle)
        ("hull_outline", rounded_rect_pts(0.0, 0.0, 1.76, 1.76, 0.34, 12), "#0F172A"),
        # 2. Inner crisp alabaster chassis face
        ("hull_fill", rounded_rect_pts(0.0, 0.0, 1.56, 1.56, 0.25, 12), "#F8FAFC"),
        # 3. Structural scaffold frame outline
        ("scaffold_outline", chamfer_rect_pts(-0.04, -0.02, 1.24, 1.24, 0.14), "#0F172A"),
        # 4. Scaffold body (#1E293B dark slate)
        ("scaffold_fill", chamfer_rect_pts(-0.04, -0.02, 1.08, 1.08, 0.10), "#1E293B"),
        # 5. Recessed template bay outline
        ("bay_outline", rounded_rect_pts(0.02, -0.08, 0.80, 0.80, 0.08, 8), "#0F172A"),
        # 6. Recessed template bay fill
        ("bay_fill", rounded_rect_pts(0.02, -0.08, 0.70, 0.70, 0.05, 8), "#334155"),
        # 7. Left vertical scaffold stem (clean 0.07 gap to cartridge)
        ("stem_v_out", rounded_rect_pts(-0.38, 0.06, 0.26, 0.90, 0.06, 8), "#0F172A"),
        ("stem_v_fill", rounded_rect_pts(-0.38, 0.06, 0.14, 0.78, 0.03, 8), "#F1F5F9"),
        # 8. Injected template cartridge (flush with scaffold right edge at x=0.58)
        ("cart_outline", chamfer_rect_pts(0.20, 0.16, 0.76, 0.76, 0.12), "#0F172A"),
        ("cart_fill", chamfer_rect_pts(0.20, 0.16, 0.60, 0.60, 0.08), "#F97316"),
    ]
    if not simplified:
        layers.extend(
            [
                # 9. Cartridge top highlight strip
                ("cart_hi", chamfer_rect_pts(0.20, 0.32, 0.48, 0.12, 0.04), "#FDBA74"),
                # 10. Cartridge inner deterministic slot cutout
                ("slot_out", rounded_rect_pts(0.20, 0.06, 0.36, 0.20, 0.05, 8), "#0F172A"),
                ("slot_fill", rounded_rect_pts(0.20, 0.06, 0.24, 0.10, 0.02, 8), "#F8FAFC"),
            ]
        )
    # 11. Bottom-right registration pip (sky blue with dark outline)
    layers.extend(
        [
            ("pip_out", circle_pts(0.34, -0.34, 0.16, 32), "#0F172A"),
            ("pip_fill", circle_pts(0.34, -0.34, 0.095, 32), "#0EA5E9"),
        ]
    )

    for idx, (name, pts, color) in enumerate(layers):
        add_2d_polygon(name, pts, z=idx * 0.01, hex_color=color)

    return layers


def export_svg(layers: list[tuple[str, list[tuple[float, float]], str]], out_path: Path) -> None:
    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">',
    ]
    for name, pts, color in layers:
        coords = " ".join(f"{(x + 1.0) * 256.0:.2f},{(1.0 - y) * 256.0:.2f}" for x, y in pts)
        lines.append(f'  <polygon id="{name}" points="{coords}" fill="{color}" />')
    lines.append("</svg>")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    layers = build_scene(simplified=False)
    raw_render = LOGO_DIR / "_render_1024.png"
    bpy.context.scene.render.filepath = str(raw_render)
    bpy.ops.render.render(write_still=True)

    img = Image.open(raw_render).convert("RGBA")
    for size in (512, 256):
        img.resize((size, size), Image.Resampling.LANCZOS).save(LOGO_DIR / f"logo_{size}.png")
    img.resize((512, 512), Image.Resampling.LANCZOS).save(LOGO_DIR / "logo.png")
    img.resize((512, 512), Image.Resampling.LANCZOS).save(DOCS_ICONS / "logo.png")
    img.resize((64, 64), Image.Resampling.LANCZOS).save(DOCS_ICONS / "favicon.png")
    raw_render.unlink(missing_ok=True)

    # Simplified bold pass for 32x32 favicon crispness
    build_scene(simplified=True)
    raw_small = LOGO_DIR / "_render_256.png"
    bpy.context.scene.render.filepath = str(raw_small)
    bpy.ops.render.render(write_still=True)
    small_img = Image.open(raw_small).convert("RGBA")
    small_img.resize((32, 32), Image.Resampling.LANCZOS).save(LOGO_DIR / "logo_32.png")
    raw_small.unlink(missing_ok=True)

    export_svg(layers, LOGO_DIR / "logo.svg")
    export_svg(layers, DOCS_ICONS / "favicon.svg")
    print("Blender 2D outlined icon rendered and exported.")


if __name__ == "__main__":
    main()
