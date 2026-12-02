# vendor-risk-assistant

Vendor security reviews eat time. A reviewer has a short list of requirements and a pile of documents the vendor sent, and the evidence for each requirement is buried in those documents. This tool reads the documents and drafts a first pass, with a citation and a review flag, so the reviewer can go straight to the gaps.

## How it works

1. Each requirement is scored against the sections of the vendor markdown files with TF-IDF. Words that show up in fewer sections count more. There is no vector database.
2. Only the closest sections are sent to Claude. Claude is told to use that text and nothing else. It rates the requirement met, partial, or missing, and it writes a short rationale, a citation (the file and the section heading), and a confidence of high, medium, or low.
3. If no section is close enough, Claude is not called. The rationale says the vendor documents do not cover the requirement, the rating is missing, and there is no citation.
4. `needs_review` is true when the rating is not met, or when the confidence is not high. A person reviews those rows before relying on them.
5. The tool writes two files in the output folder. The CSV is one row per requirement. The markdown file is a one page summary: an overall rating of low, medium, or high risk, the gaps, and plain follow-up questions to send the vendor.

The vendor name comes from the documents folder. For `samples/vendors/exampleco-north/` the files are `out/exampleco-north-assessment.csv` and `out/exampleco-north-summary.md`.

A citation is the file name and the section heading. When more than one section is used, the citations are separated by a semicolon.

The CSV columns are `id`, `requirement`, `rating`, `rationale`, `citation`, `confidence`, and `needs_review`. `rating` is met, partial, or missing. `confidence` is high, medium, or low.

### Overall rating

The overall rating is a simple count.

Each missing requirement counts as 2. Each partial requirement counts as 1. A requirement rated met counts as 0.

A total of 0 is low risk. A total of 1 or 2 is medium risk. A total of 3 or more is high risk.

## Quickstart

Python 3.11 or newer. From this directory:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

You can also run `python -m vendor_risk` from this directory without installing.

The API key is taken from the environment variable `ANTHROPIC_API_KEY`. The tool does not read a key from a file, and it does not write the key to the output or the log.

```bash
export ANTHROPIC_API_KEY="your key"
python -m vendor_risk assess \
  --vendor-docs samples/vendors/exampleco-north/ \
  --checklist samples/checklist.csv \
  --out out/
```

The default model is `claude-sonnet-5-5`. Pass `--model` to use another id.

`out/` and `.env` are listed in `.gitignore`.

## Mock and real

`--mock` runs the same steps without calling the API and without a key. The mock rates each requirement from the words in the retrieved sections. Nothing is retrieved when no section scores at least 0.20, and the rating is then missing. Above that, the rating is met only when the closest section scores at least 0.35 and every content word in the requirement appears in the retrieved text. Content words are what remains after short words such as "the" and "and" are dropped. If a section matches but a content word is missing, or the score is under 0.35, the rating is partial. The rationale is the first sentence of the retrieved text, so it stays inside the documents. The same input always produces the same files.

On a real run, Claude reads those same excerpts and decides met, partial, or missing. The mock does not.

```bash
python -m vendor_risk assess \
  --vendor-docs samples/vendors/exampleco-north/ \
  --checklist samples/checklist.csv \
  --out out/ \
  --mock
```

That command prints:

```text
Vendor: exampleco-north
Overall: low risk
Met: 8
Partial: 0
Missing: 0
Need review: 0
```

The same checklist against ExampleCo South prints:

```text
Vendor: exampleco-south
Overall: high risk
Met: 5
Partial: 2
Missing: 1
Need review: 3
```

Two rows from the ExampleCo South CSV:

```csv
id,requirement,rating,rationale,citation,confidence,needs_review
IR-1,Customers receive notice of a security incident within a stated time.,partial,Customers receive notice of a security incident after an internal review.,incident-notice.md: Customer notice,medium,true
SUB-1,A list of subprocessors is kept and customers are notified before a change to that list of subprocessors.,missing,The vendor documents do not cover this requirement.,,low,true
```

The checklist columns are `id` and `requirement`. The eight requirements cover multi-factor authentication for administrator and workforce access, encryption at rest and in transit, security incident notice to customers within a stated time, backups and restore testing, a subprocessor list and notice of changes, access reviews, vulnerability management, and data deletion at contract end.

Two fictional vendors are in `samples/vendors/`. ExampleCo North is a made up library software company, and its documents cover the checklist. ExampleCo South is a made up grocery app. Its incident notice does not state a time, its backup text does not mention restore testing, and it has no subprocessor list. Neither company is real. Each folder has an about file that says so. The documents were written for this tool.

## Limits

A person still decides what to send the vendor and whether to accept the risk. The tool reads only the files you give it. A rating of met means the supplied text supports the requirement. Checking that the practice is real remains the reviewer's job. This version leaves web lookups, control framework mapping, and weighted scores out.

## Demo (real run)

On December 2, 2026 the real CLI was run with the default model `claude-sonnet-5-5`, against commit `ecd428b`. The commands were:

```bash
python -m vendor_risk assess \
  --vendor-docs samples/vendors/exampleco-north/ \
  --checklist samples/checklist.csv \
  --out out/
```

```bash
python -m vendor_risk assess \
  --vendor-docs samples/vendors/exampleco-south/ \
  --checklist samples/checklist.csv \
  --out out/
```

ExampleCo North printed:

```text
Vendor: exampleco-north
Overall: low risk
Met: 8
Partial: 0
Missing: 0
Need review: 0
```

ExampleCo South printed:

```text
Vendor: exampleco-south
Overall: high risk
Met: 5
Partial: 2
Missing: 1
Need review: 3
```

The output files are [exampleco-north-assessment.csv](samples/demo-output-2026-12-02/exampleco-north-assessment.csv), [exampleco-north-summary.md](samples/demo-output-2026-12-02/exampleco-north-summary.md), [exampleco-south-assessment.csv](samples/demo-output-2026-12-02/exampleco-south-assessment.csv), and [exampleco-south-summary.md](samples/demo-output-2026-12-02/exampleco-south-summary.md).

ExampleCo South has three gaps in [its summary](samples/demo-output-2026-12-02/exampleco-south-summary.md).

`IR-1` is partial. The rationale says the excerpt does not state any time frame for the notice. The citation is `incident-notice.md: Customer notice`.

`BKP-1` is partial. The rationale says the excerpt does not mention any restore testing of those backups. The citation is `backups.md: Backups`.

`SUB-1` is missing. The rationale says the vendor documents do not cover this requirement. There is no citation.

The three follow-up questions in that summary are:

> 1. Which part of this requirement is not in the documents you sent? Customers receive notice of a security incident within a stated time.
> 2. Which part of this requirement is not in the documents you sent? Customer data is backed up and restore testing is performed on those backups.
> 3. How do you meet this requirement, and which document describes it? A list of subprocessors is kept and customers are notified before a change to that list of subprocessors.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

GitHub Actions runs those tests on push and on pull request. The workflow does not use secrets.
