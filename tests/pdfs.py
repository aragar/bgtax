"""Makes small PDF files for the tests. The repository holds no PDF, so that a real statement can't slip in."""


CYRILLIC = "[96/endash 178/afii10055 185/afii61352 187/guillemotright 192" + "".join(f"/afii{n}" for n in [*range(10017, 10023), *range(10024, 10050), *range(10065, 10071), *range(10072, 10098)]) + "]"      # where the code page cp1251 has them


def pdf(path, *pages, size=(842, 595)):
    """Each page is a list of (x, distance from the top, text). The letters are 8 points Helvetica, or Cyrillic if a page has any."""
    width, height = size
    cyrillic = any("Ѐ" <= c <= "ӿ" for page in pages for *_, t in page for c in t)
    escaped = lambda t: t.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)").encode("cp1251" if cyrillic else "cp1252")
    coding = f"<</Type/Encoding/BaseEncoding/WinAnsiEncoding/Differences{CYRILLIC}>>/FirstChar 192/LastChar 255/Widths[{'556 ' * 64}]" if cyrillic else "/WinAnsiEncoding"
    objects = [b"<</Type/Catalog/Pages 2 0 R>>",
               f"<</Type/Pages/Count {len(pages)}/Kids[{' '.join(f'{4 + 2 * n} 0 R' for n in range(len(pages)))}]>>".encode(),
               f"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding{coding}>>".encode()]
    for n, page in enumerate(pages):
        content = b"BT/F1 8 Tf " + b"".join(b"1 0 0 1 %d %d Tm(%s)Tj " % (x, height - top, escaped(t)) for x, top, t in page) + b"ET"
        objects += [f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {width} {height}]/Resources<</Font<</F1 3 0 R>>>>/Contents {5 + 2 * n} 0 R>>".encode(),
                    b"<</Length %d>>stream\n%s\nendstream" % (len(content), content)]
    out, places = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (n, body)
    table = b"".join(b"%010d 00000 n \n" % p for p in places)
    path.write_bytes(out + b"xref\n0 %d\n0000000000 65535 f \n%strailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, table, len(objects) + 1, len(out)))
    return path


def lines(text, top=40, step=12):
    """The lines of a text under each other."""
    return [(40, top + step * n, line) for n, line in enumerate(text.splitlines()) if line.strip()]
