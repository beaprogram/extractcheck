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
    "ignore": ("Document ref", "Warehouse number", "Exchange rate", "Phone", "Draft estimate"),
}
FIELDS = tuple(key for key in LABELS if key != "ignore")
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


def make_pdf(rows, layout, scanned=False):
    target = io.BytesIO()
    c = Canvas(target, pagesize=(612, 792), invariant=1)
    c.setFillColorRGB(0.07, 0.17, 0.22)
    c.rect(0, 712, 612, 80, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 27)
    c.drawString(56, 744, "Purchase order")
    c.setFont("Helvetica", 11)
    c.drawString(57, 725, "Fictional vendor document  /  ExtractCheck")
    for index, (label, value) in enumerate(rows):
        y = 659 - index * 43
        c.setStrokeColorRGB(.83, .87, .88)
        c.line(55, y - 15, 555, y - 15)
        c.setFillColorRGB(.10, .16, .20)
        if layout % 2 == 0:
            c.setFont("Courier", 16)
        else:
            c.setFont("Helvetica", 17)
        c.drawString(58, y, label + ": " + str(value))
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
                   not inconsistent, "scanned" if scanned else "digital")
