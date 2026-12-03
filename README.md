# ExtractCheck

ExtractCheck turns fictional purchase orders and two-line shipping invoices into structured data with a review step. Reviewers can select any suggested field to see its source page and highlighted text, correct an invalid total, and export approved values with their evidence and audit trail.

![Review screen showing a highlighted uncertain quantity on a fictional shipping invoice](docs/review.png)

## Try the demo

Run from the repository root, then open [localhost:8054](http://localhost:8054).

```sh
docker compose up --build
```

Choose **Open sample scan**, then **Source** beside **Line 1 quantity**. The scan contains an ambiguous digit, an incorrect line charge, and a document total that disagrees with the two printed lines plus freight. Enter quantity 20, correct both amounts, and record the reason. After approval, open the JSON export with the original evidence and edited values. The demo accepts English-language PDFs in the supported templates of up to six pages and 8 MiB. Use test documents for this local, single-workspace app.

## Accuracy on the synthetic study

| Method | Exact fields across 48 documents | Exact fields on 12 unseen-label documents | Documents flagged for review |
|---|---:|---:|---:|
| Exact canonical labels | 96 / 384 | 0 / 96 | 40 / 48 |
| Exact aliases used in training | 288 / 384 | 0 / 96 | 22 / 48 |
| Character n-gram logistic regression | 382 / 384 | 94 / 96 | 13 / 48 |

All methods received the same Tesseract output. The held-out values cover 32 purchase orders and 16 two-line shipping invoices, with equal numbers of digital and scanned inputs. The model matched 191 of 192 fields in each input group. Its two failures involved intentionally ambiguous quantity tokens that remained flagged for review. Validation flagged all 11 documents with seeded arithmetic errors, and no incorrect fields appeared in an unflagged document in this fixture set.

The UI distinguishes missing values, uncertain extractions, and arithmetic contradictions. Shipping-invoice checks compare each quantity × rate to its printed line amount, then separately compare the printed lines plus freight to the grand total. The reported accuracy describes these synthetic templates.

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
