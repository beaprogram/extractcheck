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

from .fixtures import FIELDS, LABELS, PDFIUM_LOCK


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
    if field == "quantity":
        if not re.fullmatch(r"[0-9]+", raw) or not 1 <= int(raw) <= 1_000_000:
            raise ValueError("Quantity must be a positive whole number")
        return int(raw)
    if field in {"rate", "total"}:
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
    for line in lines:
        if ":" in line.value:
            label, raw = line.value.split(":", 1)
            if label.strip() and raw.strip():
                candidates.append((label.strip(), raw.strip(), line))
    dictionary = {label.casefold(): field for field, labels in LABELS.items()
                  for label in (labels[:1] if method == "baseline" else labels)}
    chosen = {}
    notices = []
    if method == "model" and candidates:
        estimator = model()
        scores = estimator.predict_proba([item[0] for item in candidates])
        guesses = [(str(estimator.classes_[values.argmax()]), float(values.max())) for values in scores]
    else:
        guesses = [(dictionary.get(item[0].casefold(), "ignore"), 1.0) for item in candidates]
    for (_, raw, line), (field, score) in zip(candidates, guesses, strict=True):
        if field == "ignore" or score < .46:
            continue
        try:
            value = value_of(field, raw)
        except ValueError as error:
            notices.append(f"{field}: {error}")
            continue
        proposed = {"value": value, "page": line.page, "source": line.value,
                    "box": line.box, "label_score": round(score, 3)}
        if field in chosen and chosen[field]["value"] != value:
            notices.append(f"{field}: conflicting source values")
        if field not in chosen or score > chosen[field]["label_score"]:
            chosen[field] = proposed
    return {"fields": chosen, "issues": list(dict.fromkeys(notices + validate({k:v["value"] for k,v in chosen.items()})))}


def validate(values):
    issues = []
    for field in FIELDS:
        if field not in values:
            issues.append(f"{field}: field is missing")
    if not issues and Decimal(values["total"]) != Decimal(values["rate"]) * values["quantity"]:
        issues.append("total: printed amount differs from quantity × unit rate")
    return issues
