"""Render the 1600x800 high-readability social preview at 2x supersampling."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
WOFF2_DIR = ROOT / "docs" / "assets" / "fonts"
LOGO_PATH = ROOT / "assets" / "logo" / "logo_512.png"
OUT_MAIN = ROOT / "assets" / "social_preview.png"
OUT_DOCS = ROOT / "docs" / "assets" / "social_preview.png"


def _resolve_ttf_dir(tmp_dir: Path) -> Path:
    weights = ("Regular", "Medium", "SemiBold", "Bold")
    env_dir = os.environ.get("BLDRX_FONT_DIR")
    if env_dir:
        candidate = Path(env_dir)
        if candidate.is_dir() and all(
            (candidate / f"JetBrainsMonoNerdFont-{w}.ttf").is_file() for w in weights
        ):
            return candidate
    for weight in weights:
        woff2 = WOFF2_DIR / f"JetBrainsMonoNerdFont-{weight}.woff2"
        ttf = tmp_dir / f"JetBrainsMonoNerdFont-{weight}.ttf"
        font = TTFont(str(woff2))
        font.flavor = None
        font.save(str(ttf))
    return tmp_dir


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="bldrx-fonts-") as tmp:
        font_dir = _resolve_ttf_dir(Path(tmp))

        def load_font(weight: str, size: int) -> ImageFont.FreeTypeFont:
            return ImageFont.truetype(str(font_dir / f"JetBrainsMonoNerdFont-{weight}.ttf"), size)

        # 2x supersampled canvas -> downsampled cleanly to 1600x800 (2:1 GitHub social ratio)
        w, h = 3200, 1600
        img = Image.new("RGBA", (w, h), "#F7F6F2")
        draw = ImageDraw.Draw(img)

        # Architectural hairline grid
        grid_color = (214, 211, 203, 180)
        for x in range(160, w, 160):
            draw.line([(x, 0), (x, h)], fill=grid_color, width=2)
        for y in range(160, h, 160):
            draw.line([(0, y), (w, y)], fill=grid_color, width=2)

        # Outer structural ink frame + hardware orange top accent bar
        frame_pad = 56
        draw.rectangle(
            [frame_pad, frame_pad, w - frame_pad, h - frame_pad],
            fill="#FFFFFF",
            outline="#0F172A",
            width=8,
        )
        draw.rectangle([frame_pad, frame_pad, w - frame_pad, frame_pad + 22], fill="#F97316")

        # Vertical hairline divider separating emblem bay from specification column
        div_x = 960
        draw.line([(div_x, frame_pad + 22), (div_x, h - frame_pad)], fill="#D6D3CB", width=4)

        # Left column: Large Blender 2D outlined emblem (700x700 at 2x -> 350x350 final)
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((700, 700), Image.Resampling.LANCZOS)
        logo_x = frame_pad + (div_x - frame_pad - 700) // 2
        logo_y = 240
        img.alpha_composite(logo, (logo_x, logo_y))

        # Bold high-contrast version block below logo
        f_badge = load_font("Bold", 54)
        f_meta = load_font("SemiBold", 44)
        badge_box = [logo_x + 20, 1015, logo_x + 680, 1130]
        draw.rectangle(badge_box, fill="#0F172A")
        draw.text(
            ((badge_box[0] + badge_box[2]) / 2.0, (badge_box[1] + badge_box[3]) / 2.0),
            "v1.0.0  ·  MIT",
            font=f_badge,
            fill="#F8FAFC",
            anchor="mm",
        )
        draw.text(
            ((badge_box[0] + badge_box[2]) / 2.0, 1210),
            "PYTHON 3.11+",
            font=f_meta,
            fill="#475569",
            anchor="mm",
        )

        # Right column: Oversized, unmistakable typography
        rx = div_x + 110
        f_eyebrow = load_font("Bold", 48)
        f_title = load_font("Bold", 232)
        f_sub = load_font("Medium", 66)
        f_code = load_font("Medium", 48)
        f_spec = load_font("Bold", 44)

        draw.text(
            (rx, 160),
            "DETERMINISTIC REPO INFRASTRUCTURE",
            font=f_eyebrow,
            fill="#C2410C",
        )
        draw.text((rx - 8, 224), "bldrx", font=f_title, fill="#0F172A")
        draw.text(
            (rx, 505),
            "Inject, diff, and sync reusable CI/CD,",
            font=f_sub,
            fill="#334155",
        )
        draw.text(
            (rx, 592),
            "lint, license, and project templates.",
            font=f_sub,
            fill="#334155",
        )

        # High-contrast engineering terminal block (no macOS traffic lights)
        term_box = [rx, 735, w - frame_pad - 96, 1170]
        draw.rectangle(term_box, fill="#0F172A", outline="#0F172A", width=4)
        draw.rectangle([term_box[0], term_box[1], term_box[0] + 18, term_box[3]], fill="#F97316")

        tx = rx + 62
        draw.text(
            (tx, 795),
            "$ bldrx inject --templates ci-python,github,agents",
            font=f_code,
            fill="#F8FAFC",
        )
        draw.text((tx, 895), "  CREATE  .github/workflows/ci.yml", font=f_code, fill="#38BDF8")
        draw.text((tx, 975), "  CREATE  AGENTS.md   +   SECURITY.md", font=f_code, fill="#38BDF8")
        draw.text(
            (tx, 1068), "$ bldrx check --diff  ->  CLEAN (exit 0)", font=f_code, fill="#FDBA74"
        )

        # Bottom hairline-separated specification bar
        spec_y = 1280
        draw.line([(rx, spec_y - 36), (w - frame_pad - 96, spec_y - 36)], fill="#D6D3CB", width=4)
        specs = [
            ("100% L/B/R/F", "#0F172A"),
            ("SHA-256 LOCK", "#0F172A"),
            ("ATOMIC ROLLBACK", "#0F172A"),
        ]
        col_w = (w - frame_pad - 96 - rx) // 3
        for idx, (label, color) in enumerate(specs):
            sx = rx + idx * col_w
            if idx > 0:
                draw.line([(sx - 32, spec_y + 4), (sx - 32, spec_y + 72)], fill="#D6D3CB", width=4)
            draw.text((sx, spec_y + 12), label, font=f_spec, fill=color)

        # Downsample cleanly to 1600x800 (2:1 high-DPI GitHub social preview)
        final = img.convert("RGB").resize((1600, 800), Image.Resampling.LANCZOS)
        OUT_MAIN.parent.mkdir(parents=True, exist_ok=True)
        OUT_DOCS.parent.mkdir(parents=True, exist_ok=True)
        final.save(OUT_MAIN, optimize=True)
        final.save(OUT_DOCS, optimize=True)
        print(
            f"Social preview written: {OUT_MAIN} "
            f"({final.size[0]}x{final.size[1]}, {OUT_MAIN.stat().st_size} bytes)"
        )


if __name__ == "__main__":
    main()
