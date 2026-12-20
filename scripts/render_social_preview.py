"""Render the 1280x640 social preview at 2x supersampling with JetBrainsMono Nerd Font."""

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
    env_dir = os.environ.get("BLDRX_FONT_DIR")
    if env_dir and Path(env_dir).is_dir():
        return Path(env_dir)
    for weight in ("Regular", "Medium", "SemiBold", "Bold"):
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

        w, h = 2560, 1280
        img = Image.new("RGBA", (w, h), "#F5F5F7")
        draw = ImageDraw.Draw(img)

        # Subtle architectural hairline grid
        grid_color = (226, 232, 240, 180)
        for x in range(160, w, 160):
            draw.line([(x, 0), (x, h)], fill=grid_color, width=2)
        for y in range(160, h, 160):
            draw.line([(0, y), (w, y)], fill=grid_color, width=2)

        # Main elevated white card with crisp hairline border
        pad = 96
        draw.rounded_rectangle(
            [pad, pad, w - pad, h - pad],
            radius=44,
            fill="#FFFFFF",
            outline="#D2D2D7",
            width=3,
        )

        # Left column: Blender 2D outlined emblem
        logo = Image.open(LOGO_PATH).convert("RGBA").resize((460, 460), Image.Resampling.LANCZOS)
        img.alpha_composite(logo, (200, 260))

        # Version pill under logo (mathematically centered)
        f_pill = load_font("SemiBold", 34)
        pill_box = (248, 770, 612, 842)
        draw.rounded_rectangle(
            list(pill_box), radius=36, fill="#F5F5F7", outline="#D2D2D7", width=2
        )
        pill_cx = (pill_box[0] + pill_box[2]) / 2.0
        pill_cy = (pill_box[1] + pill_box[3]) / 2.0
        draw.text((pill_cx, pill_cy), "v1.0.0  MIT", font=f_pill, fill="#1D1D1F", anchor="mm")

        # Right column: Crisp typography
        rx = 760
        f_eyebrow = load_font("SemiBold", 32)
        f_title = load_font("Bold", 132)
        f_sub = load_font("Regular", 44)
        f_code = load_font("Medium", 36)
        f_tag = load_font("Medium", 30)

        draw.text(
            (rx, 200), "DETERMINISTIC REPOSITORY INFRASTRUCTURE", font=f_eyebrow, fill="#0066CC"
        )
        draw.text((rx, 258), "bldrx", font=f_title, fill="#1D1D1F")
        draw.text(
            (rx, 430), "Inject, diff, verify, and sync reusable CI/CD,", font=f_sub, fill="#424245"
        )
        draw.text(
            (rx, 492), "lint, license, and project templates cleanly.", font=f_sub, fill="#424245"
        )

        # Crisp dark terminal preview strip
        term_box = [rx, 595, w - 180, 885]
        draw.rounded_rectangle(term_box, radius=24, fill="#0F172A", outline="#1E293B", width=3)
        draw.text(
            (rx + 42, 636),
            "$ bldrx inject --templates ci-python,github,agents",
            font=f_code,
            fill="#F8FAFC",
        )
        draw.text(
            (rx + 42, 706),
            "  CREATE   .github/workflows/ci.yml  (ci-python)",
            font=f_code,
            fill="#38BDF8",
        )
        draw.text(
            (rx + 42, 766),
            "  CREATE   AGENTS.md                 (agents)",
            font=f_code,
            fill="#38BDF8",
        )
        draw.text(
            (rx + 42, 822), "$ bldrx check --diff  ->  CLEAN (exit 0)", font=f_code, fill="#F97316"
        )

        # Bottom capability pills (mathematically centered vertically)
        pills = [
            "100% L/B/R/F Tested",
            "SHA-256 + HMAC Manifests",
            "Transactional Rollback",
            "Python 3.11+",
        ]
        px = rx
        py = 948
        ph = 66
        for label in pills:
            bbox = draw.textbbox((0, 0), label, font=f_tag)
            tw = bbox[2] - bbox[0]
            pw = tw + 52
            draw.rounded_rectangle(
                [px, py, px + pw, py + ph], radius=18, fill="#F5F5F7", outline="#D2D2D7", width=2
            )
            draw.text(
                (px + pw / 2.0, py + ph / 2.0), label, font=f_tag, fill="#1D1D1F", anchor="mm"
            )
            px += pw + 24

        # Downsample to exact 1280x640
        final = img.convert("RGB").resize((1280, 640), Image.Resampling.LANCZOS)
        OUT_MAIN.parent.mkdir(parents=True, exist_ok=True)
        OUT_DOCS.parent.mkdir(parents=True, exist_ok=True)
        final.save(OUT_MAIN, optimize=True)
        final.save(OUT_DOCS, optimize=True)
        print(f"Social preview written: {OUT_MAIN} ({final.size[0]}x{final.size[1]})")


if __name__ == "__main__":
    main()
