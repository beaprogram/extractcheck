"""Trained label recognition, evidence coordinates and deterministic approval checks."""
import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import io
import re
import subprocess

import pypdfium2 as pdfium
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

from .fixtures import FIELDS, INVOICE_FIELDS, LABELS, LINE_FIELDS, PDFIUM_LOCK


@dataclass(frozen=True)
class Line:
    page: int
    value: str
    box: tuple[float, float, float, float]


@lru_cache(maxsize=1)
def model():
    texts, classes = [], []
    for field, labels in LABELS.items():
        for label in labels:
            forms = (label, label.lower(), label.upper(), label.replace(" ", "-"),
                     label + " no", label.replace("a", "4"), label + " value")
            texts.extend(forms)
            classes.extend([field] * len(forms))
    classifier = make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5)),
                               LogisticRegression(C=18, max_iter=500, random_state=23))
    return classifier.fit(texts, classes)


def ocr(data):
    if not data.startswith(b"%PDF-"):
        raise ValueError("Upload a PDF")
    pages = []
    with PDFIUM_LOCK, pdfium.PdfDocument(data) as document:
        if not 1 <= len(document) <= 6:
            raise ValueError("Supported PDFs contain one to six pages")
        for number in range(len(document)):
            page = document[number]
            width, height = page.get_size()
            if min(width, height) <= 0:
                raise ValueError("Unsupported page dimensions")
            png = io.BytesIO()
            page.render(scale=min(2.15, 2000 / max(width, height))).to_pil().save(png, "PNG")
            pages.append(png.getvalue())
    for number, png in enumerate(pages, start=1):
        yield from read_tsv(png, number)


def read_tsv(png, number):
    try:
        finished = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"],
            input=png, capture_output=True, timeout=20, check=True,
        )
    except (subprocess.SubprocessError, FileNotFoundError) as error:
        raise ValueError("OCR did not finish. Try a shorter, sharper PDF.") from error
    reader = csv.DictReader(io.StringIO(finished.stdout.decode(errors="replace")), delimiter="\t")
    grouped = {}
    width = height = 1
    for row in reader:
        if row["level"] == "1":
            width, height = int(row["width"]), int(row["height"])
        if row["level"] != "5" or not row["text"].strip():
            continue
        key = row["block_num"], row["par_num"], row["line_num"]
        left, top, w, h = (int(row[field]) for field in ("left", "top", "width", "height"))
        grouped.setdefault(key, []).append((row["text"], left, top, left + w, top + h))
    for parts in grouped.values():
        yield Line(number, " ".join(part[0] for part in parts), (
            round(min(p[1] for p in parts) / width, 4),
            round(min(p[2] for p in parts) / height, 4),
            round(max(p[3] for p in parts) / width, 4),
            round(max(p[4] for p in parts) / height, 4),
        ))


def value_of(field, raw):
    raw = raw.strip().replace("—", "-")
    key = field.removesuffix("_2")
    if key == "quantity":
        if not re.fullmatch(r"[0-9]+", raw) or not 1 <= int(raw) <= 1_000_000:
            raise ValueError("Quantity must be a positive whole number")
        return int(raw)
    if key in {"rate", "line_total", "freight", "total"}:
        if not re.fullmatch(r"\$?\s*[0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,2})?", raw):
            raise ValueError("Expected a non-negative amount with at most two decimals")
        try:
            number = Decimal(raw.replace("$", "").replace(",", "").strip())
            if number > 1_000_000_000:
                raise ValueError("Amount exceeds the demo's supported range")
            return f"{number:.2f}"
        except InvalidOperation as error:
            raise ValueError("Invalid amount") from error
    if not raw or len(raw) > 100:
        raise ValueError("Expected a short non-empty value")
    return raw


def extract(lines, method="model"):
    candidates = []
    invoice = any("shipping invoice" in line.value.casefold() for line in lines)
    for line in lines:
        if ":" not in line.value:
            continue
        label, raw = (piece.strip() for piece in line.value.split(":", 1))
        second = re.match(r"^line [2z]\s+(.+)$", label, flags=re.IGNORECASE)
        if second:
            invoice = True
            label = second.group(1)
        if label and raw:
            candidates.append((label, raw, line, bool(second)))
    required = INVOICE_FIELDS if invoice else FIELDS
    dictionary = {label.casefold(): field for field, labels in LABELS.items()
                  for label in (labels[:1] if method == "baseline" else labels)}
    chosen = {}
    flags = set()
    if method == "model" and candidates:
        estimator = model()
        scores = estimator.predict_proba([item[0] for item in candidates])
        guesses = [(str(estimator.classes_[values.argmax()]), float(values.max())) for values in scores]
    else:
        guesses = [(dictionary.get(item[0].casefold(), "ignore"), 1.0) for item in candidates]
    for (label, raw, line, second), (family, score) in zip(candidates, guesses, strict=True):
        field = family + "_2" if second else family
        if family == "ignore" or field not in required or (second and family not in LINE_FIELDS):
            continue
        if score < .46:
            flags.add(("uncertain", field, f"{field}: label could not be assigned confidently"))
            continue
        try:
            value = value_of(field, raw)
        except ValueError as error:
            flags.add(("uncertain", field, f"{field}: {error}"))
            # Preserve the OCR line and bounding box even when its value is unusable.
            value = None
        proposed = {"value": value, "page": line.page, "source": line.value, "box": line.box,
                    "label_score": round(score, 3)}
        if field in chosen and chosen[field]["value"] != value:
            flags.add(("uncertain", field, f"{field}: conflicting source values"))
        existing = chosen.get(field)
        rank = (value is not None, score)
        if existing is None or rank > (existing["value"] is not None, existing["label_score"]):
            chosen[field] = proposed
    for field, candidate in chosen.items():
        if candidate["label_score"] < .72 and candidate["value"] is not None:
            flags.add(("uncertain", field, f"{field}: verify the proposed label and value"))
    values = {key: item["value"] for key, item in chosen.items() if item["value"] is not None}
    flags.update(validation_flags(values, required))
    findings = [{"kind": kind, "field": field, "message": message} for kind, field, message in sorted(flags)]
    return {"document_type": "Shipping invoice" if invoice else "Purchase order", "required_fields": list(required),
            "fields": chosen, "findings": findings, "issues": [finding["message"] for finding in findings]}


def validation_flags(values, required):
    flags = [("missing", field, f"{field}: field is missing") for field in required if field not in values]
    if "line_total" not in required:
        if {"total", "rate", "quantity"} <= values.keys() and Decimal(values["total"]) != Decimal(values["rate"]) * values["quantity"]:
            flags.append(("validation", "total", "total: printed amount differs from quantity × unit rate"))
        return flags
    for line, suffix in enumerate(("", "_2"), start=1):
        total, rate, quantity = (name + suffix for name in ("line_total", "rate", "quantity"))
        if {total, rate, quantity} <= values.keys() and Decimal(values[total]) != Decimal(values[rate]) * values[quantity]:
            flags.append(("validation", total, f"Line {line} amount differs from quantity × unit rate"))
    if {"total", "line_total", "line_total_2", "freight"} <= values.keys():
        expected = sum(Decimal(values[key]) for key in ("line_total", "line_total_2", "freight"))
        if Decimal(values["total"]) != expected:
            flags.append(("validation", "total", "Document total differs from line amounts plus freight"))
    return flags


def validate(values, required=FIELDS):
    return [message for _, _, message in validation_flags(values, required)]
