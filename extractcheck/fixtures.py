"""Deterministic fictional purchase orders for training and evaluation."""
from dataclasses import dataclass
from decimal import Decimal
import io
import random
from threading import RLock
from time import gmtime

from PIL import Image, ImageFilter
from reportlab.pdfgen.canvas import Canvas
import pypdfium2 as pdfium

PDFIUM_LOCK = RLock()

LABELS = {
    "order_id": ("Order ID", "Purchase reference", "PO identifier"),
    "vendor": ("Vendor", "Supplier name", "Account supplier"),
    "item": ("Item", "Stock code", "Catalogue item"),
    "quantity": ("Quantity", "Units ordered", "Ordered qty"),
    "rate": ("Unit rate", "Price per unit", "Unit cost"),
    "total": ("Total amount", "Order total", "Grand total"),
    "line_total": ("Line amount", "Extended cost", "Row charge"),
    "freight": ("Freight", "Shipping fee", "Delivery charge"),
    "ignore": ("Document ref", "Warehouse number", "Exchange rate", "Phone", "Draft estimate"),
}
FIELDS = ("order_id", "vendor", "item", "quantity", "rate", "total")
LINE_FIELDS = ("item", "quantity", "rate", "line_total")
INVOICE_FIELDS = ("order_id", "vendor", *LINE_FIELDS, *(key + "_2" for key in LINE_FIELDS), "freight", "total")
UNSEEN_LABELS = dict(zip(FIELDS, (
    "Order identifier", "Vendor account", "Stock item code", "Quantity ordered", "Unit cost CAD", "Grand order total",
)))


@dataclass
class Fixture:
    name: str
    pdf: bytes
    expected: dict
    consistent: bool
    mode: str
    layout: str = "purchase_order"


def make_pdf(rows, layout, scanned=False, title="Purchase order"):
    target = io.BytesIO()
    c = Canvas(target, pagesize=(612, 792), invariant=1)
    left = (56, 75, 43)[layout % 3]
    blue = (0.07, 0.17, 0.22)
    if layout % 3 == 0:
        c.setFillColorRGB(*blue)
        c.rect(0, 712, 612, 80, stroke=0, fill=1)
        c.setFillColorRGB(1, 1, 1)
    else:
        c.setFillColorRGB(*blue)
        c.rect(left, 706, 490, 2 if layout % 3 == 1 else 6, stroke=0, fill=1)
    c.setFont("Helvetica-Bold", 27)
    c.drawString(left, 744, title)
    c.setFont("Helvetica", 11)
    c.drawString(left + 1, 725, "Fictional vendor document  /  ExtractCheck")
    pitch = min(43, 555 / max(1, len(rows) - 1))
    for index, (label, value) in enumerate(rows):
        y = 665 - index * pitch
        if layout % 3 == 2 and index % 2 == 0:
            c.setFillColorRGB(.92, .94, .95)
            c.rect(left - 8, y - 12, 515, 30, stroke=0, fill=1)
        if layout % 3 != 1:
            c.setStrokeColorRGB(.83, .87, .88)
            c.line(left - 8, y - 15, left + 500, y - 15)
        c.setFillColorRGB(.10, .16, .20)
        if layout % 2 == 0:
            c.setFont("Courier", 16)
        else:
            c.setFont("Helvetica", 17)
        c.drawString(left, y, label + ": " + str(value))
    c.save()
    if not scanned:
        return target.getvalue()
    with PDFIUM_LOCK, pdfium.PdfDocument(target.getvalue()) as doc:
        image = doc[0].render(scale=1.45).to_pil().convert("RGB")
    cleaned = image.filter(ImageFilter.GaussianBlur(.35))
    output = io.BytesIO()
    cleaned.save(output, "PDF", resolution=105, quality=62, creationDate=gmtime(0), modDate=gmtime(0))
    return output.getvalue()


def make_fixture(seed, variant, scanned=False, inconsistent=False):
    rng = random.Random(seed)
    order_id = f"PO-{rng.randint(12000, 89898)}"
    item = f"SKU-{rng.randint(2100, 9800)}"
    quantity = rng.randint(2, 45)
    rate = Decimal(rng.randint(450, 2800)) / 100
    total = rate * quantity + (Decimal("7.25") if inconsistent else 0)
    expected = {"order_id": order_id, "vendor": "Alder Supply", "item": item,
                "quantity": quantity, "rate": f"{rate:.2f}", "total": f"{total:.2f}"}
    selected = [(UNSEEN_LABELS[key] if variant == 3 else LABELS[key][variant], expected[key]) for key in FIELDS]
    selected.extend([("Draft estimate", "12.00"), ("Document ref", "COPY-17")])
    rng.shuffle(selected)
    return Fixture(f"case-{seed}", make_pdf(selected, variant, scanned), expected,
                   not inconsistent, "scanned" if scanned else "digital", f"PO-{variant % 3 + 1}")



def make_invoice(seed, variant, *, scanned=False, fault=None, ambiguous=False):
    rng = random.Random(seed)
    quantity, quantity_2 = (20 if ambiguous else rng.randint(3, 45)), rng.randint(3, 30)
    rate, rate_2 = Decimal(rng.randint(650, 2300)) / 100, Decimal(rng.randint(400, 1400)) / 100
    line_total = rate * quantity + (Decimal("3.75") if fault in {"line", "both"} else 0)
    line_total_2 = rate_2 * quantity_2
    freight = Decimal("9.50")
    total = line_total + line_total_2 + freight + (Decimal("7.25") if fault in {"document", "both"} else 0)
    values = {
        "order_id": f"DS-{rng.randint(10000, 99999)}",
        "vendor": "Alder Supply", "item": "SKU-2168", "quantity": quantity,
        "rate": f"{rate:.2f}", "line_total": f"{line_total:.2f}",
        "item_2": "SKU-4419", "quantity_2": quantity_2, "rate_2": f"{rate_2:.2f}",
        "line_total_2": f"{line_total_2:.2f}", "freight": f"{freight:.2f}", "total": f"{total:.2f}",
    }
    alternates = {**UNSEEN_LABELS, "line_total": "Extended line cost", "freight": "Shipping service fee"}
    rows = []
    for field, value in values.items():
        key = field.removesuffix("_2")
        label = alternates[key] if variant == 3 else LABELS[key][variant]
        if field.endswith("_2"):
            label = "Line 2 " + label
        printed = "2O?" if ambiguous and field == "quantity" else value
        rows.append((label, printed))
    if variant == 1:
        rows[2:6] = reversed(rows[2:6])
    elif variant in (2, 3):
        rows[10:] = reversed(rows[10:])
    rows.append(("Document ref", "COPY-27"))
    return Fixture(f"invoice-{seed}", make_pdf(rows, variant, scanned, "Shipping invoice"),
                   values, fault is None, "scanned" if scanned else "digital", f"SI-{variant % 3 + 1}")
