#!/usr/bin/env python3
"""Post-process Platane/snk SVG to:
1. Extend the white snake from 4 segments to 9 smooth tapered segments.
2. Shrink and round the corners of the bottom contribution progress bar.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


SNAKE_SEGMENTS = [
    # (size, rx, opacity)
    (14.4, 4.6, 1.00),
    (13.5, 4.3, 0.98),
    (12.6, 4.0, 0.95),
    (11.8, 3.8, 0.92),
    (11.0, 3.5, 0.89),
    (10.2, 3.3, 0.85),
    (9.4, 3.0, 0.82),
    (8.6, 2.8, 0.78),
    (7.8, 2.6, 0.74),
]

BAR_HEIGHT = 6
BAR_RADIUS = 3
BAR_Y = 138
BAR_SCALE_X = 0.62  # compact progress bar (~526px wide instead of full ~849px)


def parse_s0_keyframes(css: str) -> list[tuple[float, float, float]]:
    """Extract ordered (pct, x, y) keyframes from @keyframes s0."""
    m = re.search(r"@keyframes s0\{(.*?)\}\.s\.s0", css)
    if not m:
        raise ValueError("Could not locate @keyframes s0 in SVG")

    body = m.group(1)
    entries: list[tuple[float, float, float]] = []
    for block in re.finditer(
        r"([0-9.,%]+)\{transform:translate\((-?[0-9.]+)px,(-?[0-9.]+)px\)\}", body
    ):
        pct_str, x_str, y_str = block.groups()
        x_val = float(x_str)
        y_val = float(y_str)
        for p in pct_str.split(","):
            p = p.strip().rstrip("%")
            if p:
                entries.append((float(p), x_val, y_val))

    entries.sort(key=lambda item: item[0])
    return entries


def interp_pos(
    frames: list[tuple[float, float, float]], t: float
) -> tuple[float, float]:
    """Linearly interpolate (x, y) at percentage t in [0, 100]."""
    if t <= frames[0][0]:
        return frames[0][1], frames[0][2]
    if t >= frames[-1][0]:
        return frames[-1][1], frames[-1][2]

    for i in range(len(frames) - 1):
        t0, x0, y0 = frames[i]
        t1, x1, y1 = frames[i + 1]
        if t0 <= t <= t1:
            if t1 == t0:
                return x1, y1
            ratio = (t - t0) / (t1 - t0)
            return x0 + (x1 - x0) * ratio, y0 + (y1 - y0) * ratio
    return frames[-1][1], frames[-1][2]


def build_shifted_keyframes(
    s0_frames: list[tuple[float, float, float]], shift_pct: float
) -> tuple[str, tuple[float, float]]:
    """Shift s0 keyframes forward by shift_pct (wrapping cleanly across 0%/100%)."""
    shifted: list[tuple[float, float, float]] = []
    for pct, x, y in s0_frames:
        # Skip duplicate wrap endpoint at 0 if shift > 0; we compute exact 0% and 100% below
        if pct == 0.0 and shift_pct > 0:
            continue
        new_pct = (pct + shift_pct) % 100.0
        shifted.append((new_pct, x, y))

    # Sample exact position at t=0% (which corresponds to s0 at (100 - shift_pct) % 100)
    src_t0 = (100.0 - shift_pct) % 100.0
    x0, y0 = interp_pos(s0_frames, src_t0)

    shifted.append((0.0, x0, y0))
    shifted.append((100.0, x0, y0))

    # Deduplicate near-identical percentages and sort
    shifted.sort(key=lambda item: item[0])
    deduped: list[tuple[float, float, float]] = []
    for pct, x, y in shifted:
        if deduped and abs(deduped[-1][0] - pct) < 1e-4:
            continue
        deduped.append((pct, x, y))

    parts = [
        f"{pct:.2f}%{{transform:translate({x:.1f}px,{y:.1f}px)}}"
        for pct, x, y in deduped
    ]
    return "".join(parts), (x0, y0)


def customize_svg(svg_path: Path) -> None:
    svg = svg_path.read_text(encoding="utf-8")

    # Ensure snake color variable is pure white
    svg = re.sub(r"--cs:[^;}]+", "--cs:#ffffff", svg)

    # Extract animation duration (ms) to compute exact 1-step percentage
    dur_match = re.search(r"\.s\{[^}]*?(\d+)ms", svg)
    if not dur_match:
        raise ValueError("Could not find snake animation duration in SVG")
    duration_ms = int(dur_match.group(1))
    step_pct = (100.0 / duration_ms) * 100.0  # 100ms per grid step in Platane/snk

    s0_frames = parse_s0_keyframes(svg)

    # Replace existing @keyframes s0..s3 + .s.s0..s3 rules with 9-segment rules
    snake_css_block = re.search(
        r"@keyframes s0\{.*?\}\.s\.s\d+\{[^}]*\}", svg
    )
    if not snake_css_block:
        raise ValueError("Could not locate existing snake CSS rules")

    new_snake_css_parts: list[str] = []
    for idx, (_size, _rx, opacity) in enumerate(SNAKE_SEGMENTS):
        kf_body, (x0, y0) = build_shifted_keyframes(s0_frames, idx * step_pct)
        new_snake_css_parts.append(f"@keyframes s{idx}{{{kf_body}}}")
        op_rule = f";opacity:{opacity:.2f}" if opacity < 1.0 else ""
        new_snake_css_parts.append(
            f".s.s{idx}{{transform:translate({x0:.1f}px,{y0:.1f}px);animation-name:s{idx}{op_rule}}}"
        )

    svg = (
        svg[: snake_css_block.start()]
        + "".join(new_snake_css_parts)
        + svg[snake_css_block.end() :]
    )

    # Replace existing <rect class="s s0".../> elements with 9 tapered white segments
    new_snake_rects: list[str] = []
    for idx, (size, rx, _opacity) in enumerate(SNAKE_SEGMENTS):
        offset = (16.0 - size) / 2.0
        new_snake_rects.append(
            f'<rect class="s s{idx}" x="{offset:.2f}" y="{offset:.2f}" '
            f'width="{size:.1f}" height="{size:.1f}" rx="{rx:.1f}" ry="{rx:.1f}"/>'
        )
    svg = re.sub(
        r'(?:<rect class="s s\d+"[^>]*/>)+',
        "".join(new_snake_rects),
        svg,
    )

    # Shrink and round the bottom progress bar (<rect class="u u0".../>)
    u_matches = list(re.finditer(r'<rect class="u u\d+"[^>]*/>', svg))
    if u_matches:
        max_right = 0.0
        rewritten_u: list[str] = []
        for m in u_matches:
            tag = m.group(0)
            xm = re.search(r'x="([0-9.]+)"', tag)
            wm = re.search(r'width="([0-9.]+)"', tag)
            if xm and wm:
                max_right = max(max_right, float(xm.group(1)) + float(wm.group(1)))
            tag = re.sub(r'height="[0-9.]+"', f'height="{BAR_HEIGHT}"', tag)
            tag = re.sub(r'y="[0-9.]+"', 'y="0"', tag)
            rewritten_u.append(tag)

        compact_w = round(max_right * BAR_SCALE_X, 1) if max_right > 0 else 526.0
        bar_markup = (
            f'<defs><clipPath id="progress-pill">'
            f'<rect x="0" y="{BAR_Y}" width="{compact_w}" height="{BAR_HEIGHT}" '
            f'rx="{BAR_RADIUS}" ry="{BAR_RADIUS}"/></clipPath></defs>'
            f'<rect x="0" y="{BAR_Y}" width="{compact_w}" height="{BAR_HEIGHT}" '
            f'rx="{BAR_RADIUS}" ry="{BAR_RADIUS}" fill="#161b22"/>'
            f'<g clip-path="url(#progress-pill)">'
            f'<g transform="translate(0,{BAR_Y}) scale({BAR_SCALE_X},1)">'
            f'{"".join(rewritten_u)}</g></g>'
        )

        first_start = u_matches[0].start()
        last_end = u_matches[-1].end()
        svg = svg[:first_start] + bar_markup + svg[last_end:]

        # Tighten viewBox height slightly to reduce bottom whitespace
        svg = re.sub(
            r'viewBox="(-?\d+) (-?\d+) (\d+) 192" width="(\d+)" height="192"',
            r'viewBox="\1 \2 \3 180" width="\4" height="180"',
            svg,
        )

    svg_path.write_text(svg, encoding="utf-8")
    print(f"Customized snake SVG: {svg_path} ({len(svg)} bytes, {len(SNAKE_SEGMENTS)} segments)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: customize-snake.py <path-to-svg>", file=sys.stderr)
        sys.exit(1)
    customize_svg(Path(sys.argv[1]))
