"""Auto-detect the blank print area of an uploaded letterhead sheet.

The clinic uploads its full printed letterhead (header design, footer,
centre watermark). Invoice/prescription content must print only inside
the blank area, so on upload we estimate the four content margins (mm,
A4-equivalent: 210x297) and let the clinic fine-tune them by dragging
the preview rectangle in Settings.

Two strategies, both fail-soft (return None -> keep existing margins):

* Image letterhead: strong-ink row/column density. Faint watermarks
  (light grey / low saturation) are below the ink threshold, so the
  header/footer bands stand out and the blank middle stays blank.
* PDF letterhead: geometry of placed images, text and painted paths
  from the content stream. A large centred image that touches neither
  edge is treated as a watermark and ignored; header/footer boxes that
  hug an edge set the margins. A single full-page image is analysed
  with the image strategy.
"""
import io

PAGE_W_MM = 210.0
PAGE_H_MM = 297.0
DEFAULTS = {"top": 42.0, "bottom": 18.0, "left": 15.0, "right": 15.0}
PAD_MM = 3.0


def _round_half(v):
    return round(v * 2) / 2.0


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _result(top, bottom, left, right, confidence, method):
    margins = {
        "top": _round_half(_clamp(top, 12, 110)),
        "bottom": _round_half(_clamp(bottom, 8, 70)),
        "left": _round_half(_clamp(left, 5, 45)),
        "right": _round_half(_clamp(right, 5, 45)),
    }
    # Keep a usable content area whatever the sheet looks like.
    if margins["top"] + margins["bottom"] > PAGE_H_MM - 70:
        margins["bottom"] = max(8.0, PAGE_H_MM - 70 - margins["top"])
    if margins["left"] + margins["right"] > PAGE_W_MM - 80:
        margins["right"] = max(5.0, PAGE_W_MM - 80 - margins["left"])
    return {"margins": margins, "confidence": confidence, "method": method}


# ---------------------------------------------------------------- image
def _ink_mask(image):
    """Binary mask (255 = strong ink) ignoring faint watermarks."""
    from PIL import Image, ImageChops

    img = image.convert("RGBA")
    white = Image.new("RGBA", img.size, (255, 255, 255, 255))
    img = Image.alpha_composite(white, img).convert("RGB")
    # Downscale for speed; margins only need ~0.5mm precision.
    max_w = 640
    if img.width > max_w:
        img = img.resize((max_w, max(1, round(img.height * max_w / img.width))),
                         Image.LANCZOS)
    r, g, b = img.split()
    darkest = ImageChops.darker(ImageChops.darker(r, g), b)
    lightest = ImageChops.lighter(ImageChops.lighter(r, g), b)
    saturation = ImageChops.subtract(lightest, darkest)
    dark = darkest.point(lambda v: 255 if v < 185 else 0)
    colourful = saturation.point(lambda v: 255 if v > 45 else 0)
    return ImageChops.lighter(dark, colourful)


def _density(mask, axis):
    """Ink fraction per row (axis='row') or per column (axis='col')."""
    from PIL import Image

    if axis == "row":
        strip = mask.resize((1, mask.height), Image.BOX)
        return [v / 255.0 for v in strip.tobytes()]
    strip = mask.resize((mask.width, 1), Image.BOX)
    return [v / 255.0 for v in strip.tobytes()]


def _clusters(density, threshold=0.0015, gap=6):
    """(start, end) index clusters of ink, merging gaps <= gap px."""
    clusters = []
    start = None
    last = None
    for i, d in enumerate(density):
        if d > threshold:
            if start is None:
                start = i
            elif i - last > gap:
                clusters.append((start, last))
                start = i
            last = i
    if start is not None:
        clusters.append((start, last))
    return clusters


def detect_from_image(data):
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception:
        return None
    try:
        mask = _ink_mask(image)
    except Exception:
        return None
    w, h = mask.size
    if w < 50 or h < 50:
        return None
    rows = _density(mask, "row")
    row_clusters = _clusters(rows, gap=max(3, round(h * 0.008)))
    if not row_clusters:
        return None

    def y_mm(px):
        return px / h * PAGE_H_MM

    # Header: ink clusters that start in the top fifth and end in the
    # top third. A centre watermark either is faint (excluded) or runs
    # far below the top third, so it cannot pose as the header.
    header_ends = [y_mm(end) for start, end in row_clusters
                   if start < h * 0.22 and end < h * 0.34]
    top = max(header_ends) + PAD_MM if header_ends else DEFAULTS["top"]
    # Footer: clusters ending near the bottom, starting in the bottom third.
    footer_starts = [PAGE_H_MM - y_mm(start) for start, end in row_clusters
                     if end > h * 0.80 and start > h * 0.62]
    bottom = max(footer_starts) + PAD_MM if footer_starts else DEFAULTS["bottom"]

    # Sides: look only in the blank middle band (between header and
    # footer) so a full-width header does not fake a side strip; a real
    # side design/border still shows there.
    band_top = int((top / PAGE_H_MM) * h)
    band_bottom = int(((PAGE_H_MM - bottom) / PAGE_H_MM) * h)
    left = right = 12.0
    if band_bottom - band_top > h * 0.2:
        band = mask.crop((0, band_top, w, band_bottom))
        cols = _density(band, "col")
        col_clusters = _clusters(cols, threshold=0.01,
                                 gap=max(3, round(w * 0.008)))
        for start, end in col_clusters:
            if start < w * 0.03 and end < w * 0.22:
                left = max(left, end / w * PAGE_W_MM + PAD_MM)
            if end > w * 0.97 and start > w * 0.78:
                right = max(right, (w - start) / w * PAGE_W_MM + PAD_MM)

    confidence = "high" if header_ends and footer_starts else (
        "medium" if header_ends or footer_starts else "low")
    if confidence == "low":
        return None
    return _result(top, bottom, left, right, confidence, "image-ink")


# ------------------------------------------------------------------ PDF
def _mat_mul(m, n):
    """PDF matrices [a b c d e f]: apply n first, then m."""
    a, b, c, d, e, f = m
    g, h, i, j, k, l = n
    return [a * g + b * i, a * h + b * j,
            c * g + d * i, c * h + d * j,
            e * g + f * i + k, e * h + f * j + l]


def _mat_point(m, x, y):
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def _image_ink_bbox(data):
    """Ink bbox of an embedded image as fractions (x0, y0, x1, y1),
    y measured from the top. None if it cannot be analysed."""
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(data))
        image.load()
        mask = _ink_mask(image)
    except Exception:
        return None
    bbox = mask.getbbox()
    if not bbox:
        return None
    x0, y0, x1, y1 = bbox
    return x0 / mask.width, y0 / mask.height, x1 / mask.width, y1 / mask.height


def _pdf_boxes(page):
    """Placed-content boxes (x0, y0, x1, y1) in PDF points, y from bottom."""
    from pypdf.generic import ContentStream

    boxes = []
    # Embedded images by XObject name, to refine placement boxes to the
    # ink inside them (a header PNG often has white padding).
    embedded = {}
    try:
        for img in page.images:
            name = str(getattr(img, "name", "") or "")
            embedded[name.rsplit(".", 1)[0]] = img.data
    except Exception:
        embedded = {}

    ctm = [1, 0, 0, 1, 0, 0]
    stack = []
    fill = (0, 0, 0)
    stroke = (0, 0, 0)
    pending = []  # path points awaiting a paint operator

    def add_box(points, kind):
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        if max(xs) - min(xs) > 0.5 and max(ys) - min(ys) > 0.5:
            boxes.append((min(xs), min(ys), max(xs), max(ys), kind))

    try:
        stream = ContentStream(page.get_contents(), page.pdf)
        operations = stream.operations
    except Exception:
        operations = []
    for operands, op in operations:
        op = op.decode() if isinstance(op, bytes) else str(op)
        try:
            nums = [float(o) for o in operands]
        except (TypeError, ValueError):
            nums = []
        if op == "q":
            stack.append((ctm, fill, stroke))
        elif op == "Q":
            if stack:
                ctm, fill, stroke = stack.pop()
        elif op == "cm" and len(nums) == 6:
            ctm = _mat_mul(nums, ctm)
        elif op == "g" and nums:
            fill = (nums[0],) * 3
        elif op == "G" and nums:
            stroke = (nums[0],) * 3
        elif op == "rg" and len(nums) == 3:
            fill = tuple(nums)
        elif op == "RG" and len(nums) == 3:
            stroke = tuple(nums)
        elif op == "k" and len(nums) == 4:
            fill = tuple(1 - min(1, c + nums[3]) for c in nums[:3])
        elif op == "K" and len(nums) == 4:
            stroke = tuple(1 - min(1, c + nums[3]) for c in nums[:3])
        elif op == "Do" and operands:
            corners = [_mat_point(ctm, x, y)
                       for x, y in ((0, 0), (1, 0), (0, 1), (1, 1))]
            xs = [p[0] for p in corners]
            ys = [p[1] for p in corners]
            x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
            name = str(operands[0]).lstrip("/")
            frac = _image_ink_bbox(embedded[name]) if name in embedded else None
            if frac:
                fx0, fy0, fx1, fy1 = frac
                boxes.append((x0 + fx0 * (x1 - x0),
                              y1 - fy1 * (y1 - y0),
                              x0 + fx1 * (x1 - x0),
                              y1 - fy0 * (y1 - y0), "image"))
            else:
                boxes.append((x0, y0, x1, y1, "image"))
        elif op == "re" and len(nums) == 4:
            x, y, w, h = nums
            pending += [_mat_point(ctm, x, y), _mat_point(ctm, x + w, y + h)]
        elif op in ("m", "l") and len(nums) == 2:
            pending.append(_mat_point(ctm, nums[0], nums[1]))
        elif op == "c" and len(nums) == 6:
            pending.append(_mat_point(ctm, nums[4], nums[5]))
        elif op in ("f", "F", "f*", "B", "B*", "b", "b*"):
            if pending and min(fill) < 0.96:  # skip white fills
                add_box(pending, "path")
            pending = []
        elif op in ("S", "s"):
            if pending and min(stroke) < 0.96:
                add_box(pending, "path")
            pending = []
        elif op in ("W", "W*", "n"):
            pending = []  # clip / no-paint: not visible ink

    # Real text (many Word letterheads carry the header as an image,
    # but vector-text letterheads exist too).
    def visitor(text, cm, tm, _font, font_size):
        if not text or not text.strip():
            return
        m = _mat_mul(tm, cm)
        x, y = _mat_point(m, 0, 0)
        size = abs(font_size or 10)
        width = max(4.0, len(text.strip()) * size * 0.52)
        boxes.append((x, y - size * 0.25, x + width, y + size * 0.85, "text"))

    try:
        page.extract_text(visitor_text=visitor)
    except Exception:
        pass
    return boxes


def detect_from_pdf(data):
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if not reader.pages:
            return None
        page = reader.pages[0]
        page_w = float(page.mediabox.width)
        page_h = float(page.mediabox.height)
    except Exception:
        return None
    if page_w <= 0 or page_h <= 0:
        return None

    boxes = _pdf_boxes(page)
    # One full-page image: analyse its pixels directly.
    for x0, y0, x1, y1, kind in boxes:
        if kind == "image" and (x1 - x0) > page_w * 0.92 and (y1 - y0) > page_h * 0.92:
            try:
                for img in page.images:
                    result = detect_from_image(img.data)
                    if result:
                        result["method"] = "pdf-fullpage-image"
                        return result
            except Exception:
                pass
            break

    header_bottoms = []
    footer_tops = []
    left = right = 12.0
    for x0, y0, x1, y1, kind in boxes:
        w_frac = (x1 - x0) / page_w
        h_frac = (y1 - y0) / page_h
        if w_frac > 0.92 and h_frac > 0.92:
            continue  # full-page background/clip
        # Centre watermark: big, touches neither top nor bottom edge.
        if (w_frac > 0.5 and h_frac > 0.3
                and (page_h - y1) > page_h * 0.06 and y0 > page_h * 0.06):
            continue
        from_top = (page_h - y1) / page_h * PAGE_H_MM
        to_bottom_of_box = (page_h - y0) / page_h * PAGE_H_MM
        if from_top < PAGE_H_MM * 0.22 and to_bottom_of_box < PAGE_H_MM * 0.38:
            header_bottoms.append(to_bottom_of_box)
        from_bottom = y0 / page_h * PAGE_H_MM
        to_top_of_box = y1 / page_h * PAGE_H_MM
        if from_bottom < PAGE_H_MM * 0.22 and to_top_of_box < PAGE_H_MM * 0.38:
            footer_tops.append(to_top_of_box)
        if h_frac > 0.35:  # tall side strip / border
            if x0 < page_w * 0.03 and w_frac < 0.22:
                left = max(left, x1 / page_w * PAGE_W_MM + PAD_MM)
            if x1 > page_w * 0.97 and w_frac < 0.22:
                right = max(right, (page_w - x0) / page_w * PAGE_W_MM + PAD_MM)

    if not header_bottoms and not footer_tops:
        return None
    top = max(header_bottoms) + PAD_MM if header_bottoms else DEFAULTS["top"]
    bottom = max(footer_tops) + PAD_MM if footer_tops else DEFAULTS["bottom"]
    confidence = "high" if header_bottoms and footer_tops else "medium"
    return _result(top, bottom, left, right, confidence, "pdf-geometry")


def detect_letterhead_margins(data, content_type=None):
    """Best-effort blank-area margins for an uploaded letterhead sheet.

    Returns {"margins": {top,bottom,left,right}, "confidence", "method"}
    or None when nothing reliable was found (caller keeps defaults /
    the clinic's existing margins). Never raises."""
    if not data:
        return None
    try:
        if data.startswith(b"%PDF-") or content_type == "application/pdf":
            return detect_from_pdf(data)
        return detect_from_image(data)
    except Exception:
        return None
