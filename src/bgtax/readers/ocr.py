"""Text recognition for pages that are only a picture. It runs on this computer and sends nothing out."""

MARK = "[read from a picture]"


def available():
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def lines(page):
    """The words on the page as lines, top to bottom and left to right."""
    import numpy
    from rapidocr_onnxruntime import RapidOCR
    image = numpy.array(page.to_image(resolution=200).original.convert("RGB"))
    found, _ = RapidOCR()(image)
    rows = []
    for box, text, _ in sorted(found or [], key=lambda x: x[0][0][1]):
        top = box[0][1]
        if rows and top - rows[-1][0] < 12:
            rows[-1][1].append((box[0][0], text))
        else:
            rows.append((top, [(box[0][0], text)]))
    return "\n".join(" ".join(t for _, t in sorted(row)) for _, row in rows)
