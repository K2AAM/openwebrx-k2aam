"""Experimental, versioned weather-fax *image* quality estimates.

No RF measurements, OCR, or chart identity claims. Original images are unchanged.
The only external dependency is ImageMagick (already required by OpenWebRX+).
"""
import base64
import math
import shutil
import statistics
import subprocess

MODEL = 1
GRID = 24
MAX_DIM = 640
MAX_IMAGE = 16 * 1024 * 1024
MATCH_SECONDS = 120
MATCH_MIN = 0.92
EDGE_MIN = 0.82


def decoder_available():
    return bool(shutil.which("magick") or shutil.which("convert"))


def parse_pgm(raw):
    """Parse the binary P5 output produced by ImageMagick, preserving pixel bytes."""
    def token(pos):
        while pos < len(raw):
            if raw[pos] == 35:  # comment
                end = raw.find(b"\n", pos)
                if end < 0:
                    raise ValueError("Invalid image header")
                pos = end + 1
            elif raw[pos] in b" \t\r\n":
                pos += 1
            else:
                break
        end = pos
        while end < len(raw) and raw[end] not in b" \t\r\n":
            end += 1
        return raw[pos:end], end
    magic, pos = token(0)
    w, pos = token(pos)
    h, pos = token(pos)
    depth, pos = token(pos)
    if magic != b"P5" or depth != b"255" or pos >= len(raw) or raw[pos] not in b" \t\r\n":
        raise ValueError("Invalid grayscale image")
    width, height = int(w), int(h)
    # Only consume the header delimiter, not leading pixels with whitespace values.
    pos += 2 if raw[pos:pos+2] == b"\r\n" else 1
    pixels = raw[pos:]
    if not (1 <= width <= MAX_DIM and 1 <= height <= MAX_DIM) or len(pixels) != width * height:
        raise ValueError("Unexpected grayscale image size")
    return width, height, pixels


def grayscale(image, fmt):
    if fmt not in ("png", "bmp") or not image or len(image) > MAX_IMAGE:
        raise ValueError("Unsupported image format or size")
    executable = shutil.which("magick") or shutil.which("convert")
    if not executable:
        raise FileNotFoundError("ImageMagick unavailable")
    # Fixed input/output formats, stdin only, no supplied filenames or options.
    # Limit resources before decoding; single low-priority process on the control host.
    nice = shutil.which("nice")
    args = ([nice, "-n", "10"] if nice else []) + [
        executable, "-limit", "thread", "1", "-limit", "memory", "128MiB",
        "-limit", "map", "192MiB", "-limit", "disk", "0",
        "-limit", "width", "4096", "-limit", "height", "10000",
        fmt + ":-", "-background", "white", "-alpha", "remove", "-alpha", "off",
        "-colorspace", "Gray", "-resize", "%dx%d>" % (MAX_DIM, MAX_DIM), "-depth", "8", "pgm:-",
    ]
    try:
        done = subprocess.run(args, input=image, capture_output=True, timeout=12, check=False)
    except subprocess.TimeoutExpired as error:
        raise ValueError("Image analysis timed out") from error
    if done.returncode or len(done.stdout) > MAX_DIM * MAX_DIM + 4096:
        raise ValueError("ImageMagick could not decode chart within analysis limits")
    return parse_pgm(done.stdout)


def pct(values, p):
    return values[min(len(values)-1, max(0, int((len(values)-1)*p)))]


def clamp(value):
    return max(0.0, min(100.0, value))


def fingerprint(width, height, pixels):
    """Compact, coarse spatial pattern, excluding 3% margins. Used only for matching."""
    if min(width, height) < GRID * 2:
        return None
    xmargin, ymargin = max(1, int(width*.03)), max(1, int(height*.03))
    xspan, yspan = width - 2*xmargin, height - 2*ymargin
    means = []
    for by in range(GRID):
        y0, y1 = ymargin + by*yspan//GRID, ymargin + (by+1)*yspan//GRID
        for bx in range(GRID):
            x0, x1 = xmargin + bx*xspan//GRID, xmargin + (bx+1)*xspan//GRID
            total = sum(sum(pixels[y*width+x0:y*width+x1]) for y in range(y0, y1))
            means.append(round(total / ((x1-x0)*(y1-y0))))
    # Flat block patterns give misleadingly high correlations; do not match them.
    return base64.b64encode(bytes(means)).decode("ascii") if statistics.pstdev(means) >= 5 else None


def analyze_pixels(width, height, pixels, completion):
    if not (32 <= width <= MAX_DIM and 32 <= height <= MAX_DIM) or len(pixels) != width*height:
        raise ValueError("Image too small for reliable analysis")
    # Ignore the black phasing/header bar and narrow outer margins. It can
    # otherwise make a nearly blank page appear to have excellent contrast.
    margin = max(1, round(height*.04))
    pixels = pixels[margin*width:(height-margin)*width]
    height -= 2*margin
    ordered = sorted(pixels)
    low, high = pct(ordered, .02), pct(ordered, .98)
    dynamic = high-low
    baseline = max(32, dynamic)
    ink_threshold = max(18, dynamic*.18)
    ink = sum(p < high-ink_threshold for p in pixels) / len(pixels)
    content = min(1, ink/.012, (1-ink)/.10)
    contrast = clamp(dynamic/175*100) * content
    # Estimate isolated pixel events and local roughness. Thin contiguous line
    # work is less penalized than speckles; these remain appearance proxies.
    threshold = max(12, dynamic*.13)
    isolated = roughness = samples = 0
    for y in range(1, height-1, 2):
        for x in range(1, width-1, 2):
            i = y*width+x
            p = pixels[i]
            neighbors = (pixels[i-1], pixels[i+1], pixels[i-width], pixels[i+width],
                         pixels[i-width-1], pixels[i-width+1], pixels[i+width-1], pixels[i+width+1])
            roughness += abs(p - sum(neighbors)/8) / baseline
            if sum(abs(p-v) <= threshold for v in neighbors) <= 1:
                isolated += 1
            samples += 1
    roughness /= samples
    isolated /= samples
    cleanliness = clamp(100 - 210*roughness - 280*isolated)
    # Repeated abrupt row-average changes are an indication of banding/line
    # disruption, not a reliable measurement of synchronization or slant.
    means = [sum(pixels[y*width:(y+1)*width])/width for y in range(height)]
    row_diffs = [abs(a-b)/baseline for a,b in zip(means,means[1:])]
    jumps = sum(v > .12 for v in row_diffs) / len(row_diffs)
    row_consistency = clamp(100 - 350*jumps - 160*statistics.mean(row_diffs))
    # Robust bright-background estimates catch horizontal interference and
    # noise-only pages without treating normal cartographic lines as bands.
    backgrounds = [pct(sorted(pixels[y*width:(y+1)*width]), .75) for y in range(height)]
    dark_rows = sum(v < 200 for v in backgrounds)/height
    background_change = statistics.mean(abs(a-b) for a,b in zip(backgrounds,backgrounds[1:]))
    row_consistency = min(row_consistency, clamp(100-4*background_change))
    background_quality = clamp((statistics.mean(backgrounds)-145)/100*100)
    completion_metric = {"end_marker": 100, "length_limit": 70, "new_header": 55,
                         "retuned": 20, "interrupted": 15}.get(completion, 50)
    score = contrast*.24 + cleanliness*.22 + row_consistency*.20 + background_quality*.19 + completion_metric*.15
    flags = []
    if dynamic < 22 or content < .40:
        score = min(score, 20 + 25*content)
        flags.append("Low chart content or contrast")
    elif contrast < 65:
        flags.append("Low contrast")
    if cleanliness < 70:
        flags.append("Visible texture or speckle")
    if row_consistency < 75:
        flags.append("Abrupt row-average changes")
    if dark_rows > .80:
        score = min(score, 25)
        flags.append("Noise-dominated or dark page")
    elif dark_rows > .18:
        score = min(score, 65)
        flags.append("Extended dark or noisy rows")
    if completion != "end_marker":
        flags.append("Page completion not confirmed")
        score = min(score, 65 if completion in ("retuned", "interrupted", "new_header") else 85)
    score = round(clamp(score))
    pattern = (fingerprint(width, height, pixels) if score >= 40 and contrast >= 40
               and completion in ("end_marker", "length_limit") else None)
    return {"model": MODEL, "state": "scored", "score": score,
            "metrics": {"contrast": round(contrast), "cleanliness": round(cleanliness),
                        "row_consistency": round(row_consistency), "background": round(background_quality), "completion": completion_metric},
            "flags": flags, "fingerprint": pattern}


def analyze(image, metadata):
    return analyze_pixels(*grayscale(image, metadata["format"]), metadata.get("completion"))


def pearson(a, b):
    if len(a) != len(b) or not a:
        return 0.0
    ma, mb = statistics.mean(a), statistics.mean(b)
    a = [i-ma for i in a]
    b = [i-mb for i in b]
    denominator = math.sqrt(sum(i*i for i in a)*sum(i*i for i in b))
    return sum(i*j for i,j in zip(a,b))/denominator if denominator > 0 else 0.0


def edges(a):
    return [a[i+1]-a[i] for i in range(len(a)-1) if (i+1)%GRID] + [
        a[i+GRID]-a[i] for i in range(len(a)-GRID)]


def similarity(a, b):
    """Conservative spatial + edge correlation. None means not a likely match."""
    try:
        aa, bb = [base64.b64decode(v, validate=True) for v in (a,b)]
    except (ValueError, TypeError):
        return None
    if len(aa) != GRID*GRID or len(bb) != GRID*GRID:
        return None
    if min(statistics.pstdev(aa), statistics.pstdev(bb)) < 5:
        return None
    # Remove row and column averages: identical blank margins and horizontal
    # interference must not dominate chart identity. This preserves spatial
    # detail and was calibrated against simultaneous on-air captures.
    def residual(v):
        rows = [statistics.mean(v[i:i+GRID]) for i in range(0,len(v),GRID)]
        cols = [statistics.mean(v[i::GRID]) for i in range(GRID)]
        return [x-rows[i//GRID]-cols[i%GRID] for i,x in enumerate(v)]
    aa, bb = residual(aa), residual(bb)
    if min(statistics.pstdev(aa),statistics.pstdev(bb)) < 3:
        return None
    shape, edge = pearson(aa,bb), pearson(edges(aa),edges(bb))
    if shape < MATCH_MIN or edge < EDGE_MIN:
        return None
    return round(min(shape,edge), 4)


def likely_match(a, b):
    """Compare only distinct receptions with tight metadata and pattern gates.

    A match is a candidate, not a verified chart identity. Never chain matches
    transitively or combine different chart images.
    """
    if a["id"] == b["id"] or abs(a["received"]-b["received"]) > MATCH_SECONDS:
        return None
    if a["name"] == b["name"] and a["frequency"] == b["frequency"]:
        return None
    sa, sb = a.get("station"), b.get("station")
    if sa != sb or (not sa and a["frequency"] != b["frequency"]):
        return None
    qa, qb = a.get("quality") or {}, b.get("quality") or {}
    if not qa.get("fingerprint") or not qb.get("fingerprint"):
        return None
    ma, mb = a["metadata"], b["metadata"]
    try:
        ar, br = ma["height"]/ma["width"], mb["height"]/mb["width"]
        if min(ar,br) / max(ar,br) < .88:
            return None
    except (KeyError, TypeError, ZeroDivisionError):
        return None
    return similarity(qa["fingerprint"], qb["fingerprint"])
