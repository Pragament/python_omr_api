# Minimal Backend Functionality

## Purpose and status

Provide a local Python backend that reads OMR sheet images using a configured layout and writes detected responses and optional scores to CSV. The reference workflow is [OMRChecker](https://github.com/udayraj123/OMRChecker): configure a template, process a directory of images, and review exported results.

This document defines the minimal target scope. Existing implementation entry points are `main.py` and `src/entry.py`; it does not imply that every requirement below is already implemented.

## Command-line interface

```text
python3 main.py [--inputDir dir1] [--outputDir dir1]
```

Square brackets indicate optional arguments and are omitted when running a command.

| Argument | Minimal target behavior |
| --- | --- |
| `--inputDir` | Directory containing sheet images and template configuration; default `./inputs`. |
| `--outputDir` | Directory for generated results and review artifacts; default `./outputs`. |
| `--help` | Display usage and exit without processing sheets. |

```bash
python3 main.py
python3 main.py --inputDir ./inputs/exam1
python3 main.py --inputDir ./inputs/exam1 --outputDir ./outputs/exam1
```

**Current behavior:** `main.py` already accepts both directory flags and defaults the output to `outputs`. It currently requires an explicit `--inputDir` for OMR processing; running without arguments displays help. Default input-directory processing is a target change, not part of this documentation update.

## Inputs

- A readable directory containing supported OMR images, with JPG and PNG as the minimum formats.
- `template.json` describing page dimensions, field names, bubble positions, and preprocessing.
- Alignment assets referenced by the template, when required.
- For scoring, `evaluation.json` and its referenced answer key, such as `answer_key.csv`.
- Without scoring configuration, export detected responses without inventing a score.

Example run directory:

```text
inputs/exam1/
  template.json
  evaluation.json       # optional: enables scoring
  answer_key.csv        # when referenced by evaluation.json
  omr_marker.jpg        # when referenced by template.json
  sheet_001.jpg
  sheet_002.png
```

Configuration and alignment assets must not be processed as student submissions. PDFs are converted into page images by the frontend before invoking the OMR backend.

## Processing requirements

1. Validate input paths, configuration, required assets, and output write access before processing.
2. Load the layout and any scoring configuration; process sheets in a stable order.
3. Apply configured preprocessing and alignment, then detect marked responses.
4. Preserve identifier fields as text, including leading zeros in roll numbers.
5. Distinguish valid responses, blank responses, multiple marks, and unreadable sheets.
6. Calculate scores only when a valid answer key and marking scheme are available.
7. Record sheet-level failures and continue processing other readable sheets.
8. Write result files and print a summary with processed, successful, review-required, and failed counts and output locations.

## Outputs and failure behavior

- Response CSV: one row per processed sheet, source filename, configured identifiers, question responses, and score when evaluation is enabled.
- Review records: identify sheets with multiple marks or processing errors and explain the reason.
- Annotated sheet images when enabled by configuration.
- Keep original input images unchanged and isolate outputs by run to avoid mixing old and new results.

The existing engine uses `Results/`, `CheckedOMRs/`, and `Manual/` output folders, with CSV records for results, multiple marks, and errors. Consumers must discover the current run's actual result paths rather than assume one fixed CSV filename.

Minimal target exit behavior: `0` when the batch completes, including recorded sheet-level failures; nonzero for invalid configuration, an empty input batch, or a fatal processing/output error. A completed batch with review items must report them clearly in its summary.

## Backend/frontend boundary

The backend must run independently of Tkinter and without interactive debug windows in normal batch mode. The frontend prepares a run directory and invokes the same processing workflow. No HTTP server is required for this local desktop scope.

Authentication, test management, PDF conversion, cloud synchronization, parent notifications, and installer creation are outside the minimal OMR backend scope.

## Acceptance criteria

- The directory flags select the requested input and output locations.
- For the target optional-argument interface, omitting flags processes `./inputs` into `./outputs`.
- A valid sample batch produces readable CSV responses matching the configured question fields.
- Scoring follows the supplied key and marking scheme; extraction works without scoring.
- An unreadable image is reported while other valid sheets complete.
- Invalid configuration fails clearly before producing misleading results.
- A run completes without opening GUI windows or modifying original sheets.
