"""Score the rule baseline and trained extractor on identical OCR lines."""
import json
from pathlib import Path
import platform
import subprocess
import time

from extractcheck.engine import extract, ocr
from extractcheck.fixtures import make_fixture, make_invoice


def evaluate():
    counts = {}
    ocr_times = []
    for offset in range(48):
        variant = offset % 4
        scanned = (offset // 4) % 2 == 1
        if offset < 32:
            fixture = make_fixture(7750 + offset, variant, scanned, offset % 7 == 0)
        else:
            fault = {0: "line", 2: "document", 5: "both"}.get(offset % 8)
            fixture = make_invoice(7750 + offset, variant, scanned=scanned, fault=fault,
                                   ambiguous=offset in {35, 47})
        start = time.perf_counter()
        lines = list(ocr(fixture.pdf))
        ocr_times.append(1000 * (time.perf_counter() - start))
        for method in ("baseline", "dictionary", "model"):
            result = extract(lines, method)
            scored = counts.setdefault(method, {})
            for bucket in ("all", fixture.mode, fixture.layout,
                           "unseen_labels" if variant == 3 else "known_labels"):
                row = scored.setdefault(bucket, {"documents": 0, "exact_fields": 0, "expected_fields": 0,
                                                 "review_documents": 0, "wrong_fields_cleared": 0,
                                                 "inconsistent_documents": 0, "inconsistent_cleared": 0})
                row["documents"] += 1
                errors = sum(result["fields"].get(field, {}).get("value") != expected
                             for field, expected in fixture.expected.items())
                row["exact_fields"] += len(fixture.expected) - errors
                row["expected_fields"] += len(fixture.expected)
                row["review_documents"] += bool(result["issues"])
                row["wrong_fields_cleared"] += errors if not result["issues"] else 0
                row["inconsistent_documents"] += not fixture.consistent
                row["inconsistent_cleared"] += not fixture.consistent and not result["issues"]
    return {
        "fixture_generator": "48 synthetic documents (32 purchase orders and 16 shipping invoices), seeds 7750–7797",
        "ocr": subprocess.check_output(["tesseract", "--version"], text=True).splitlines()[0],
        "platform": platform.platform(), "mean_ocr_ms": round(sum(ocr_times) / len(ocr_times), 1), "results": counts,
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
