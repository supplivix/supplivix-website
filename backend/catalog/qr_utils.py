"""QR code URL building, open-redirect safety validation, and PNG/SVG/label rendering helpers."""

import base64
import html
import io
import math
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import qrcode
import qrcode.image.svg
from PIL import Image, ImageDraw, ImageFont
from qrcode.constants import ERROR_CORRECT_H

from core.config import get_site_base_url

QR_CODE_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,20}$')
DEFAULT_QR_PNG_SIZE = 1024
MIN_QR_PNG_SIZE = 128
MAX_QR_PNG_SIZE = 4096
QR_QUIET_ZONE_MODULES = 4
MIN_LABEL_DPI = 600
MAX_LOGO_QR_AREA_RATIO = 0.16

LABEL_SIZE_SPECS = {
    'small': {'cm': 3, 'dpi': MIN_LABEL_DPI, 'px': round(3.0 / 2.54 * MIN_LABEL_DPI)},
    'medium': {'cm': 5, 'dpi': MIN_LABEL_DPI, 'px': round(5.0 / 2.54 * MIN_LABEL_DPI)},
    'large': {'cm': 8, 'dpi': MIN_LABEL_DPI, 'px': round(8.0 / 2.54 * MIN_LABEL_DPI)},
}

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_LOGO_CANDIDATE_PATHS = (
    _BACKEND_DIR / 'catalog' / 'assets' / 'supplivix-logo.png',
    _BACKEND_DIR.parent / 'frontend' / 'src' / 'assets' / 'brand' / 'logo.png',
    _BACKEND_DIR.parent / 'logo.png',
)


def is_valid_qr_code_id(qr_code_id: str | None) -> bool:
    """Return True if qr_code_id matches [A-Za-z0-9_-] and is at most 20 chars."""
    if not isinstance(qr_code_id, str):
        return False
    return bool(QR_CODE_ID_RE.fullmatch(qr_code_id))


def build_qr_scan_url(qr_code_id: str) -> str:
    """Build the canonical public scan URL encoded inside product QR codes."""
    if not is_valid_qr_code_id(qr_code_id):
        raise ValueError('Invalid qr_code_id format.')
    base_url = get_site_base_url(required=True)
    return f'{base_url}/qr/{qr_code_id}'


def build_safe_redirect_url(path: str, request=None) -> str:
    """
    Build a safe redirect URL constrained strictly to our own configured domain
    (SITE_BASE_URL, or request host if SITE_BASE_URL is unset).
    Prevents open-redirect vulnerabilities.
    """
    if not isinstance(path, str) or not path.startswith('/') or path.startswith('//') or '\\' in path:
        path = '/shop'

    base_url = get_site_base_url(required=False)
    if not base_url and request is not None:
        base_url = request.build_absolute_uri('/').rstrip('/')

    if not base_url:
        return path

    target = f'{base_url}{path}'
    base_parts = urlsplit(base_url)
    target_parts = urlsplit(target)
    if (
        target_parts.scheme != base_parts.scheme
        or target_parts.netloc != base_parts.netloc
    ):
        return f'{base_url}/shop'
    return target


def build_qr_download_filename(product, fmt: str = 'png', suffix: str = 'qr') -> str:
    """Build a sanitized attachment filename based on product SKU or slug."""
    raw_identifier = (getattr(product, 'sku', '') or getattr(product, 'slug', '') or f'product-{product.pk}').strip()
    safe_identifier = re.sub(r'[^A-Za-z0-9._-]+', '-', raw_identifier).strip('.-').lower()
    if not safe_identifier:
        safe_identifier = f'product-{product.pk}'
    ext = 'svg' if fmt == 'svg' else 'png'
    return f'supplivix-{safe_identifier}-{suffix}.{ext}'


def _make_qr_matrix(data: str) -> qrcode.QRCode:
    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_H,
        box_size=16,
        border=QR_QUIET_ZONE_MODULES,
    )
    qr.add_data(data)
    qr.make(fit=True)
    return qr


def _find_logo_path() -> Path | None:
    for path in _LOGO_CANDIDATE_PATHS:
        if path.is_file():
            return path
    return None


def _compute_logo_badge_geometry(qr_total_px: float, qr_modules_count: int, logo_aspect: float) -> tuple[int, int, int]:
    """
    Compute centered white badge (w, h, pad) covering <= MAX_LOGO_QR_AREA_RATIO
    of the active QR data matrix (excluding the 4-module quiet zone).
    """
    total_modules = qr_modules_count + (2 * QR_QUIET_ZONE_MODULES)
    matrix_px = qr_total_px * (qr_modules_count / total_modules)
    max_badge_area = MAX_LOGO_QR_AREA_RATIO * (matrix_px ** 2)

    badge_w = min(matrix_px * 0.38, math.sqrt(max_badge_area * logo_aspect))
    badge_h = badge_w / logo_aspect
    if badge_w * badge_h > max_badge_area:
        scale = math.sqrt(max_badge_area / (badge_w * badge_h))
        badge_w *= scale
        badge_h *= scale

    pad = max(3, int(round(min(badge_w, badge_h) * 0.14)))
    return int(round(badge_w)), int(round(badge_h)), pad


def _build_qr_pil_image(data: str, size: int, include_logo: bool = False) -> Image.Image:
    qr = _make_qr_matrix(data)
    img = qr.make_image(fill_color='black', back_color='white').convert('RGB')
    if img.size != (size, size):
        img = img.resize((size, size), Image.Resampling.NEAREST)

    if include_logo:
        logo_path = _find_logo_path()
        if logo_path:
            with Image.open(logo_path) as raw_logo:
                logo = raw_logo.convert('RGBA')
                logo_aspect = logo.width / max(1, logo.height)
                badge_w, badge_h, pad = _compute_logo_badge_geometry(size, qr.modules_count, logo_aspect)

                cx, cy = size // 2, size // 2
                x0 = cx - (badge_w // 2)
                y0 = cy - (badge_h // 2)
                x1 = x0 + badge_w
                y1 = y0 + badge_h

                draw = ImageDraw.Draw(img)
                radius = max(4, int(min(badge_w, badge_h) * 0.14))
                draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=(255, 255, 255))

                inner_w = max(8, badge_w - (2 * pad))
                inner_h = max(8, badge_h - (2 * pad))
                resized_logo = logo.resize((inner_w, inner_h), Image.Resampling.LANCZOS)
                paste_x = cx - (inner_w // 2)
                paste_y = cy - (inner_h // 2)
                img.paste(resized_logo, (paste_x, paste_y), resized_logo)

    return img


def _extract_qr_svg_path_and_modules(data: str) -> tuple[str, int, int]:
    """Return (svg_path_d, total_modules_with_quiet_zone, qr_modules_count)."""
    qr = _make_qr_matrix(data)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buffer = io.BytesIO()
    img.save(buffer)
    svg_text = buffer.getvalue().decode('utf-8')
    match = re.search(r'<path[^>]*\sd="([^"]+)"', svg_text)
    if not match:
        raise RuntimeError('Failed to extract SVG QR path.')
    total_modules = qr.modules_count + (2 * QR_QUIET_ZONE_MODULES)
    return match.group(1), total_modules, qr.modules_count


def generate_qr_png_bytes(data: str, size: int = DEFAULT_QR_PNG_SIZE) -> bytes:
    """
    Generate a high-error-correction PNG QR code (black modules on white background,
    4-module quiet zone) resized crisply to ``size x size`` pixels.
    """
    img = _build_qr_pil_image(data, size=size, include_logo=False)
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    return buffer.getvalue()


def generate_qr_svg_bytes(data: str) -> bytes:
    """
    Generate a scalable SVG QR code (error correction H, 4-module quiet zone,
    black modules on explicit white background).
    """
    path_d, total_modules, _ = _extract_qr_svg_path_and_modules(data)
    svg_text = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<svg width="{total_modules}mm" height="{total_modules}mm" version="1.1" '
        f'viewBox="0 0 {total_modules} {total_modules}" xmlns="http://www.w3.org/2000/svg">'
        f'<rect width="100%" height="100%" fill="#ffffff"/>'
        f'<path fill="#000000" d="{path_d}"/>'
        f'</svg>'
    )
    return svg_text.encode('utf-8')


def _load_label_font(size_px: int, bold: bool = False) -> ImageFont.ImageFont:
    """Load a scalable TrueType font when available, with Pillow default fallback."""
    candidates = (
        ['arialbd.ttf', 'DejaVuSans-Bold.ttf', 'LiberationSans-Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf']
        if bold
        else ['arial.ttf', 'DejaVuSans.ttf', 'LiberationSans-Regular.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']
    )
    if os.name == 'nt':
        win_dir = os.environ.get('WINDIR', r'C:\Windows')
        win_fonts = [os.path.join(win_dir, 'Fonts', 'arialbd.ttf' if bold else 'arial.ttf')]
        candidates = [*win_fonts, *candidates]

    for font_path in candidates:
        try:
            return ImageFont.truetype(font_path, size=size_px)
        except OSError:
            continue

    try:
        return ImageFont.load_default(size=size_px)
    except TypeError:
        return ImageFont.load_default()


def _wrap_text_lines(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int, max_lines: int = 2) -> list[str]:
    words = text.strip().split()
    if not words:
        return ['Supplivix Product']

    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f'{current} {word}'
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
            if len(lines) == max_lines - 1:
                break

    if len(lines) < max_lines:
        lines.append(current)
    elif words:
        # Ellipsize last line if overflowed
        last = lines[-1]
        while len(last) > 3:
            bbox = draw.textbbox((0, 0), f'{last}...', font=font)
            if (bbox[2] - bbox[0]) <= max_width:
                break
            last = last[:-1].rstrip()
        lines[-1] = f'{last}...'

    return lines


def _wrap_svg_lines(text: str, max_chars_per_line: int = 28, max_lines: int = 2) -> list[str]:
    words = text.strip().split()
    if not words:
        return ['Supplivix Product']
    lines: list[str] = []
    current = words[0]
    for idx, word in enumerate(words[1:], start=1):
        if len(current) + 1 + len(word) <= max_chars_per_line:
            current = f'{current} {word}'
        else:
            lines.append(current)
            current = word
            if len(lines) == max_lines - 1:
                remaining = ' '.join(words[idx:])
                if len(remaining) > max_chars_per_line:
                    remaining = remaining[: max_chars_per_line - 3].rstrip() + '...'
                lines.append(remaining)
                return lines
    lines.append(current)
    return lines[:max_lines]


def generate_packaging_label_png_bytes(
    product_name: str,
    scan_url: str,
    site_url: str,
    size_key: str = 'medium',
    include_logo: bool = False,
) -> bytes:
    """
    Generate a print-ready packaging label PNG (>= 300 DPI) containing the product name,
    QR code (with optional centered logo), scan prompt, and site URL.
    """
    spec = LABEL_SIZE_SPECS[size_key]
    canvas_px = spec['px']
    dpi = spec['dpi']

    canvas = Image.new('RGB', (canvas_px, canvas_px), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)

    # Subtle outer trim border for print alignment
    border_pad = max(2, int(canvas_px * 0.01))
    draw.rectangle(
        [border_pad, border_pad, canvas_px - border_pad, canvas_px - border_pad],
        outline=(215, 220, 225),
        width=max(1, int(canvas_px * 0.002)),
    )

    inner_margin = int(canvas_px * 0.06)
    max_text_w = canvas_px - (2 * inner_margin)

    title_font = _load_label_font(max(14, int(canvas_px * 0.052)), bold=True)
    prompt_font = _load_label_font(max(12, int(canvas_px * 0.036)), bold=True)
    url_font = _load_label_font(max(10, int(canvas_px * 0.030)), bold=False)

    title_lines = _wrap_text_lines(draw, product_name, title_font, max_text_w, max_lines=2)
    line_height = max(16, int(canvas_px * 0.062))

    # Draw product name centered near top
    y_cursor = int(canvas_px * 0.05)
    for line in title_lines:
        bbox = draw.textbbox((0, 0), line, font=title_font)
        text_w = bbox[2] - bbox[0]
        draw.text(((canvas_px - text_w) // 2, y_cursor), line, fill=(17, 24, 39), font=title_font)
        y_cursor += line_height

    # Compute QR size cleanly between title and bottom footer
    footer_height = int(canvas_px * 0.14)
    available_h = canvas_px - y_cursor - footer_height - int(canvas_px * 0.03)
    qr_size = min(int(canvas_px * 0.62), available_h)
    qr_img = _build_qr_pil_image(scan_url, size=qr_size, include_logo=include_logo)

    qr_x = (canvas_px - qr_size) // 2
    qr_y = y_cursor + max(0, (available_h - qr_size) // 2)
    canvas.paste(qr_img, (qr_x, qr_y))

    # Footer lines: "Scan to view on Supplivix" + SITE_BASE_URL
    prompt_text = 'Scan to view on Supplivix'
    prompt_bbox = draw.textbbox((0, 0), prompt_text, font=prompt_font)
    prompt_w = prompt_bbox[2] - prompt_bbox[0]
    prompt_y = canvas_px - int(canvas_px * 0.125)
    draw.text(((canvas_px - prompt_w) // 2, prompt_y), prompt_text, fill=(17, 24, 39), font=prompt_font)

    url_bbox = draw.textbbox((0, 0), site_url, font=url_font)
    url_w = url_bbox[2] - url_bbox[0]
    url_y = canvas_px - int(canvas_px * 0.075)
    draw.text(((canvas_px - url_w) // 2, url_y), site_url, fill=(55, 65, 81), font=url_font)

    buffer = io.BytesIO()
    canvas.save(buffer, format='PNG', dpi=(dpi, dpi))
    return buffer.getvalue()


def generate_packaging_label_svg_bytes(
    product_name: str,
    scan_url: str,
    site_url: str,
    size_key: str = 'medium',
    include_logo: bool = False,
) -> bytes:
    """
    Generate a vector SVG packaging label sized in physical cm (3x3, 5x5, or 8x8 cm)
    reusing the shared QR matrix and optional centered logo badge.
    """
    spec = LABEL_SIZE_SPECS[size_key]
    cm = spec['cm']
    vb = 1000

    path_d, total_modules, qr_modules_count = _extract_qr_svg_path_and_modules(scan_url)
    title_lines = _wrap_svg_lines(product_name, max_chars_per_line=26, max_lines=2)

    title_elements = []
    title_y = 95 if len(title_lines) == 1 else 78
    for idx, line in enumerate(title_lines):
        escaped = html.escape(line)
        title_elements.append(
            f'<text x="500" y="{title_y + idx * 54}" '
            f'font-family="Arial, Helvetica, sans-serif" font-size="44" font-weight="700" '
            f'fill="#111827" text-anchor="middle">{escaped}</text>'
        )

    qr_vb_size = 610 if len(title_lines) == 2 else 630
    qr_x = (vb - qr_vb_size) / 2
    qr_y = 175 if len(title_lines) == 2 else 150
    qr_scale = qr_vb_size / total_modules

    logo_svg = ''
    if include_logo:
        logo_path = _find_logo_path()
        if logo_path:
            with Image.open(logo_path) as raw_logo:
                logo_aspect = raw_logo.width / max(1, raw_logo.height)
            logo_b64 = base64.b64encode(logo_path.read_bytes()).decode('ascii')
            badge_w, badge_h, pad = _compute_logo_badge_geometry(qr_vb_size, qr_modules_count, logo_aspect)
            bx = (vb / 2) - (badge_w / 2)
            by = qr_y + (qr_vb_size / 2) - (badge_h / 2)
            radius = max(8, int(min(badge_w, badge_h) * 0.14))
            inner_w = max(12, badge_w - (2 * pad))
            inner_h = max(12, badge_h - (2 * pad))
            lx = bx + pad
            ly = by + pad
            logo_svg = (
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{badge_w}" height="{badge_h}" '
                f'rx="{radius}" fill="#ffffff"/>'
                f'<image x="{lx:.1f}" y="{ly:.1f}" width="{inner_w}" height="{inner_h}" '
                f'href="data:image/png;base64,{logo_b64}" preserveAspectRatio="xMidYMid meet"/>'
            )

    safe_site = html.escape(site_url)
    svg = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<svg width="{cm}cm" height="{cm}cm" version="1.1" viewBox="0 0 {vb} {vb}" '
        f'xmlns="http://www.w3.org/2000/svg">'
        f'<rect width="1000" height="1000" fill="#ffffff"/>'
        f'<rect x="10" y="10" width="980" height="980" fill="none" stroke="#d7dce1" stroke-width="2"/>'
        f'{"".join(title_elements)}'
        f'<g transform="translate({qr_x:.2f}, {qr_y:.2f}) scale({qr_scale:.6f})">'
        f'<rect width="{total_modules}" height="{total_modules}" fill="#ffffff"/>'
        f'<path fill="#000000" d="{path_d}"/>'
        f'</g>'
        f'{logo_svg}'
        f'<text x="500" y="882" font-family="Arial, Helvetica, sans-serif" font-size="34" '
        f'font-weight="700" fill="#111827" text-anchor="middle">Scan to view on Supplivix</text>'
        f'<text x="500" y="932" font-family="Arial, Helvetica, sans-serif" font-size="28" '
        f'font-weight="400" fill="#374151" text-anchor="middle">{safe_site}</text>'
        f'</svg>'
    )
    return svg.encode('utf-8')

