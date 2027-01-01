"""Text recognition for pages that are only a picture. It runs on this computer and sends nothing out."""
from functools import cache

MARK = "[read from a picture]"


def available():
    try:
        import onnxruntime  # noqa: F401
        import rapidocr  # noqa: F401
    except ImportError:
        return False
    return True


def _refuse(url, logger):
    raise OSError('A file of the text recognition is missing or damaged. Install it again: pip install --force-reinstall --no-deps "rapidocr>=3.10,<3.11"')


@cache
def reader():
    """The models come with the package, which checks them before each start and downloads one that is missing or changed.
    This app never goes online, so the download is replaced with an error."""
    import rapidocr
    from rapidocr.utils.download_file import DownloadFile
    if not hasattr(DownloadFile, "_make_http_request"):
        raise OSError("This version of rapidocr is not known to the app")
    DownloadFile._make_http_request = staticmethod(_refuse)
    return rapidocr.RapidOCR(params={"Global.log_level": "critical"})


def lines(page):
    """The words on the page as lines, top to bottom and left to right."""
    import numpy
    found = reader()(numpy.array(page.to_image(resolution=200).original.convert("RGB")))
    words = [] if found.boxes is None else [(box[0][1], box[0][0], text) for box, text in zip(found.boxes.tolist(), found.txts, strict=True)]
    rows = []
    for top, left, text in sorted(words, key=lambda x: x[0]):
        if rows and top - rows[-1][0] < 12:
            rows[-1][1].append((left, text))
        else:
            rows.append((top, [(left, text)]))
    return "\n".join(" ".join(t for _, t in sorted(row)) for _, row in rows)
