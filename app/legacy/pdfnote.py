"""The PDF of a procurement / issuing / consumption note (Laravel made them with dompdf from
resources/views/pdf/*.blade.php). Standard library only: A4, Helvetica, same texts and table."""
from __future__ import annotations

from pathlib import Path

from ..core import current_app
from .php import arith_operand, arr, explode, to_str

PAGE_W, PAGE_H, MARGIN = 595.28, 841.89, 34.0


def pdf_dir() -> Path:
    """public/storage/pdf of the Laravel app (or legacy_api.pdf_dir)."""
    cfg = current_app.config["KS"]["legacy_api"]
    if cfg.get("pdf_dir"):
        return Path(cfg["pdf_dir"])
    from .c_customer import uploads_dir
    return uploads_dir().parent / "storage" / "pdf"


def _escape(text) -> bytes:
    raw = to_str(text).encode("cp1252", "replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


class _Page:
    """Draws from top to bottom and starts a new page when it is full."""

    def __init__(self):
        self.pages: list[list[bytes]] = [[]]
        self.y = PAGE_H - MARGIN

    def need(self, height: float) -> None:
        if self.y - height < MARGIN:
            self.pages.append([])
            self.y = PAGE_H - MARGIN

    def text(self, x, y, value, size=10, bold=False) -> None:
        font = b"F2" if bold else b"F1"
        self.pages[-1].append(b"BT /%s %g Tf %.2f %.2f Td (%s) Tj ET" % (font, size, x, y, _escape(value)))

    def center(self, value, size=12, bold=True) -> None:
        self.need(size + 6)
        self.y -= size + 4
        width = len(to_str(value)) * size * 0.53
        self.text((PAGE_W - width) / 2, self.y, value, size, bold)

    def line(self, x1, y1, x2, y2) -> None:
        self.pages[-1].append(b"0.87 G %.2f %.2f m %.2f %.2f l S 0 G" % (x1, y1, x2, y2))

    def row(self, cells, widths, bold=False, size=10, height=24.0) -> None:
        self.need(height)
        x = MARGIN
        for cell, width in zip(cells, widths):
            self.text(x + 6, self.y - height + 8, cell, size, bold)
            x += width
        self.y -= height
        self.line(MARGIN, self.y, PAGE_W - MARGIN, self.y)

    def build(self) -> bytes:
        objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
                                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
                                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]
        kids = []
        for ops in self.pages:
            stream = b"\n".join(ops)
            objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
            objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                           b"/Contents %d 0 R >>" % (PAGE_W, PAGE_H, len(objects)))
            kids.append(b"%d 0 R" % len(objects))
        objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(kids), len(kids))
        out = bytearray(b"%PDF-1.4\n")
        offsets = []
        for i, obj in enumerate(objects, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n%s\nendobj\n" % (i, obj)
        start = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
        out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
        out += b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
        return bytes(out)


def _quantity(text) -> str:
    return to_str(arith_operand(to_str(text).strip() + "", "+") + 0)


def save_note(kind: str, note_id, note: dict, company: list, vendor: list | None = None) -> None:
    """kind: "procurement", "issuing" or "consumption"; note['ingredient_list'] holds "name***qty***unit..." texts."""
    page = _Page()
    page.center(arr(company, 0)["company_name_l1"], 13)
    page.center(arr(company, 0)["company_name_l2"], 11)
    page.y -= 8
    page.center({"procurement": "PROCURMENT NOTE", "issuing": "ISSUING NOTE", "consumption": "consumption NOTE"}[kind], 17)
    page.y -= 10
    left = ["Note Details:", f"Title: {to_str(note[kind + '_ref_no'])}", f"Date: {to_str(note[kind + '_date'])}"]
    right = []
    if kind == "procurement":
        left.append(f"Status : {to_str(note['payment_status'])}")
        v = arr(vendor, 0)
        right = ["Vendor Detail: ", f"Vendor Name: {to_str(v['vendor_name'])}", f"Vendor Address: {to_str(v['vendor_address'])}",
                 f"Vendor City: {to_str(v['vendor_state'])}", "ingredient List"]
    left.append("ingredient List")
    for i in range(max(len(left), len(right))):
        page.need(16)
        page.y -= 16
        if i < len(left):
            page.text(MARGIN + 12, page.y, left[i], 12 if i == 0 else 10)
        if i < len(right):
            page.text(PAGE_W / 2, page.y, right[i], 12 if i == 0 else 10)
    page.y -= 12
    total_w = PAGE_W - 2 * MARGIN
    if kind == "procurement":
        widths = [total_w * 0.32] + [total_w * 0.136] * 5
        page.row(["ingredient", "Quantity", "Units", "Rate", "GST", "Total"], widths, True)
    else:
        widths = [total_w * 0.5, total_w * 0.25, total_w * 0.25]
        page.row(["ingredient", "Quantity", "Units"], widths, True)
    for text in note["ingredient_list"]:
        detail = explode("***", text)
        cells = [arr(detail, 0), _quantity(arr(detail, 1)), to_str(arr(detail, 2)).strip()]
        if kind == "procurement":
            cells += [to_str(arr(detail, 3)).strip(), arr(detail, 4), arr(detail, 5)]
        page.row(cells, widths)
    if kind == "procurement":
        for label, key in (("Total", "total"), ("SGST", "sgst"), ("cgst", "cgst")):
            page.row(["", "", "", "", label, note[key]], widths)
        signers = ["procurement Manager"]
    else:
        page.row(["", "Total Quantity", note["total_quantity"]], widths)
        signers = ["Canteen Incharge", "Store Incharge"]
    for signer in signers:
        page.need(70)
        page.y -= 60
        page.text(MARGIN + 6, page.y, signer, 10)
    target = pdf_dir()
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{kind}_note_{to_str(note_id)}.pdf").write_bytes(page.build())
