"""Physical ink extents, measured on the paper at the reference sampling resolution."""

from contextlib import contextmanager

import pymupdf as pdf
from PIL import Image

DPI = 600
INK_LIMIT = 240
MM_PER_BP = 25.4 / 72
WIDTH_TOL_MM = 0.1
HEIGHT_TOL_MM = 0.5


@contextmanager
def picture_page(page, index, expected_frame):
    """Measure the printed image alone when other page marks intersect its frame."""
    images = page.get_image_info()
    candidates = [i for i, item in enumerate(images)
                  if max(abs(x-y) for x, y in zip(item["bbox"], expected_frame)) < 1.1]
    if index not in candidates:
        if len(candidates) != 1:
            raise ValueError("원본과 같은 PDF 인쇄 위치의 그림을 특정할 수 없습니다.")
        index = candidates[0]
    frame = pdf.Rect(images[index]["bbox"])
    paints = [kind for kind, bounds in page.get_bboxlog() if frame.intersects(bounds)]
    if paints == ["fill-image"]:
        yield page
        return
    # Keep the exact PDF image stream, mask and placement. Draw only this occurrence on white.
    with pdf.open() as isolated:
        isolated.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
        copy = isolated[0]
        item = copy.get_image_info(xrefs=True)[index]
        if not item["xref"]:
            raise ValueError("겹친 개체 중 인쇄된 그림의 PDF 리소스를 특정할 수 없습니다.")
        transform = pdf.Matrix(1, 0, 0, -1, 0, 1) * pdf.Matrix(*item["transform"]) * ~copy.transformation_matrix
        isolated.xref_set_key(copy.xref, "Resources", f"<< /XObject << /Picture {item['xref']} 0 R >> >>")
        stream = isolated.get_new_xref()
        isolated.update_object(stream, "<<>>")
        matrix = " ".join(f"{v:.9f}" for v in transform)
        isolated.update_stream(stream, f"q {matrix} cm /Picture Do Q".encode("ascii"))
        copy.set_contents(stream)
        yield isolated.reload_page(copy)


def ink_box(page, frame=None, *, threshold=INK_LIMIT):
    """Return the printed ink in bp relative to the supplied PDF rectangle."""
    frame = pdf.Rect(frame) if frame is not None else page.rect
    zoom = DPI / 72
    pix = page.get_pixmap(matrix=pdf.Matrix(zoom, zoom), clip=frame, colorspace=pdf.csGRAY, alpha=False)
    gray = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    box = gray.point(lambda value: 255 if value < threshold else 0).getbbox()
    if box is None:
        raise ValueError("인쇄 범위에서 선이나 표기의 잉크를 찾을 수 없습니다.")
    x0, y0, x1, y1 = box
    return pdf.Rect(max(0, (pix.x + x0) / zoom - frame.x0),
                    max(0, (pix.y + y0) / zoom - frame.y0),
                    min(frame.width, (pix.x + x1) / zoom - frame.x0),
                    min(frame.height, (pix.y + y1) / zoom - frame.y0))


def map_box(box, source_width, source_height, width, height):
    sx, sy = width / source_width, height / source_height
    return pdf.Rect(box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy)


def dimensions_mm(box):
    return [round(v * MM_PER_BP, 3) for v in (box.width, box.height)]
