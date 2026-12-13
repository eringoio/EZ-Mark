# Scanning and Review

How scanned answer sheets get into EZ Mark and how unclear marks are resolved.

## Supported scan formats

- **PDF** — rasterized internally with pypdfium2 at 300 DPI (each page becomes an image).
- **JPG / JPEG / PNG** — one file per page.

Upload via the session's Scans page (bulk selection supported). Uploaded originals and processed pages are stored under the data root; demo mode rejects uploads entirely.

## What happens on upload

1. Each page is rasterized/normalized and stored.
2. The QR code is decoded; the token is matched against the sheet database for that session → the page is mapped to its sheet and student.
3. Bubbles are read by OpenCV against the exact coordinate map stored at PDF-generation time (alignment markers allow small positional drift; the drift search range is configurable in settings).
4. Each bubble becomes a response: chosen answer, fill confidence, and a verdict (confirmed / blank / multiple / invalid / needs review).

Only QR-matched pages proceed automatically. Unmatched or QR-less pages are listed for manual assignment (including spare blank sheets, which can be assigned to a student here).

## Review queue

The review queue lists only what the reader marked as unclear or conflicting:

- **Unclear marks** — fill level between thresholds or two bubbles too close in darkness (both thresholds are tunable in Settings with a live preview).
- **Blank vs multiple-mark** vs **invalid** verdicts.

For each item the reviewer sees the scanned crop image, the detected value, the question, and the correct answer (for Standard Tests), then:

- picks the intended bubble;
- marks the item blank (no answer) or invalid (doesn't count);
- uses hotkeys (answer keys, previous/next) for fast triage;
- applies **bulk page decisions** to mark every remaining unresolved item on the current page blank or invalid.

Peer Evaluation reviews the same way but fixes ratings (1–5, blank, invalid) instead of multiple-choice answers.

## Reprocessing

Uploaded batches can be reprocessed per-session or per-page:

- *Reprocess unmatched pages* re-reads only unmatched pages and keeps manual mappings and review corrections;
- *Reprocess from original upload* resets pages to the original files — this discards manual assignments, blank-sheet assignments, and review corrections for those uploads (with a confirmation dialog).

Deleting an upload removes its processed pages and responses and invalidates calculated results for the session until results are recalculated.

## Rescans and final reports

For a Standard Test, a second scan of the same assigned sheet waits for a decision. Choose **keep old** or **replace** before grading. Replacement keeps the new answers available for review. Replaced and ignored pages do not appear in per-question reports.

The reader checks the printed QR corner before alignment, including quarter turns. If alignment fails, rescan the page upright. For a manually assigned sheet with no readable QR, verify orientation yourself. A failed processing attempt rolls back the database changes for that batch. A successful full reprocess still discards corrections as described above.

For Peer Evaluation, copies of the same form share a QR. Different scans remain valid. An identical file already counted for the same group is skipped to avoid double counting. Check the page totals before exporting.

Final downloads return HTTP 409 while required sheets, duplicate decisions or reviews are outstanding. Reconcile missing sheets in the roster and check uploads before retrying. Only runs archived from results-ready status can export stored final results.

## After review

Calculated results always come from the **final reviewed responses** — the scoring service reads nothing else. When any correction lands, recalculate results (or they're recalculated by the session's finalize step) before trusting exports.
