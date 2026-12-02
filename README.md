# ExtractCheck

ExtractCheck turns fictional purchase-order PDFs into structured data with a review step. Reviewers can select any suggested field to see its source page and highlighted text, correct an invalid total, and export approved values with their evidence and audit trail.

![Review screen showing a highlighted total on a fictional purchase order](docs/review.png)

## Try the demo

Run from the repository root, then open [localhost:8054](http://localhost:8054).

```sh
docker compose up --build
```

Choose **Load scanned example**, then **Source** beside the total. The example deliberately prints an inconsistent total. Approval requires the reviewer to enter a reason and a total equal to quantity × unit rate. After approval, open the JSON export. The demo accepts English-language purchase-order PDFs of up to six pages and 8 MiB. Use test documents for this local, single-workspace app.

## Accuracy on the synthetic study

| Method | Exact fields across 32 documents | Exact fields on eight unseen-label documents |
|---|---:|---:|
| Exact canonical labels | 48 / 192 | 0 / 48 |
| Exact aliases used in training | 144 / 192 | 0 / 48 |
| Character n-gram logistic regression | 192 / 192 | 48 / 48 |

All three methods received the same Tesseract OCR lines. Digital and scanned documents contain every label variant. The value seeds are separate from training, and eight documents use aliases excluded from the training labels. The independent arithmetic check flagged all five inconsistent documents. The score displayed in the UI is the classifier's label score. These measurements reflect this synthetic fixture generator and supported template family.

[Full evaluation](evaluation.json)

## Implementation

- PDFium renders the preview and OCR pages. Tesseract word boxes are mapped to normalized page coordinates to highlight evidence.
- A local scikit-learn model classifies labels. Typed field parsing and decimal arithmetic validate values independently of the model.
- SQLite deduplicates identical PDF bytes by SHA-256. A transaction writes the final review and its audit entry together. Stale review attempts return HTTP 409.
- The evaluation and review workflow run inside Docker and require no hosted OCR or model service.

## Verify

```sh
docker compose build
docker compose run --rm app .venv/bin/python -m unittest discover -s tests -v
docker compose run --rm app .venv/bin/python -m scripts.evaluate
```
