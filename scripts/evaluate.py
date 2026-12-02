"""Score the rule baseline and trained extractor on identical OCR lines."""
import json
from pathlib import Path
import platform
import subprocess
import time

from extractcheck.engine import extract, ocr
from extractcheck.fixtures import FIELDS, make_fixture


def evaluate():
    counts = {}
    ocr_times = []
    for offset in range(32):
        fixture = make_fixture(7750 + offset, offset % 4, (offset // 4) % 2 == 1, offset % 7 == 0)
        start = time.perf_counter()
        lines = list(ocr(fixture.pdf))
        ocr_times.append(1000 * (time.perf_counter() - start))
        for method in ("baseline", "dictionary", "model"):
            result = extract(lines, method)
            scored = counts.setdefault(method, {})
            for bucket in ("all", fixture.mode, "unseen_labels" if offset % 4 == 3 else "known_labels"):
                row = scored.setdefault(bucket, {"documents": 0, "exact_fields": 0, "expected_fields": 0,
                                                 "review_documents": 0, "wrong_fields_cleared": 0,
                                                 "inconsistent_documents": 0, "inconsistent_cleared": 0})
                row["documents"] += 1
                errors = sum(result["fields"].get(field, {}).get("value") != fixture.expected[field] for field in FIELDS)
                row["exact_fields"] += len(FIELDS) - errors
                row["expected_fields"] += len(FIELDS)
                row["review_documents"] += bool(result["issues"])
                row["wrong_fields_cleared"] += errors if not result["issues"] else 0
                row["inconsistent_documents"] += not fixture.consistent
                row["inconsistent_cleared"] += not fixture.consistent and not result["issues"]
    return {
        "fixture_generator": "32 synthetic documents with seeds 7750–7781 and distinct document values",
        "ocr": subprocess.check_output(["tesseract", "--version"], text=True).splitlines()[0],
        "platform": platform.platform(), "mean_ocr_ms": round(sum(ocr_times) / len(ocr_times), 1), "results": counts,
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
