# vendor-risk-assistant

Vendor security reviews take a lot of time. The evidence is buried in long documents the vendor sent, and the reviewer has to hunt through them for each requirement. This tool reads those documents and drafts a first pass, so the reviewer can check the gaps instead of starting from a blank page.

## How it works

1. You give it a folder of markdown files from one vendor and a checklist CSV. The checklist columns are `id` and `requirement`. Headings in the markdown become the sections that can be cited.
2. Each requirement is scored against those sections with TF-IDF. Words that show up in fewer sections count more. There is no vector database.
3. Only the closest sections are sent to Claude, with instructions to use that text and nothing else. Claude rates the requirement met, partial, or missing, and returns a short rationale, one citation (the file and the section heading), and a confidence of high, medium, or low.
4. If no section is close enough, the model is not called. The row says the vendor documents do not cover the requirement, the rating is missing, and there is no citation.
5. `needs_review` is true when the rating is not met, or when the confidence is not high. A met row can still need review when the confidence is not high. That row does not add to the risk count.
6. The command writes `out/<vendor>-assessment.csv` and `out/<vendor>-summary.md`. The vendor name is the folder name. The summary gives an overall rating, the gaps, and questions to send the vendor.

The CSV columns are `id`, `requirement`, `rating`, `rationale`, `citation`, `confidence`, and `needs_review`.

The overall rating counts requirements rated missing or partial. Low risk: none are missing or partial. Medium risk: one or two are missing or partial. High risk: three or more are missing or partial. There is no weighted score.

## Quickstart

Python 3.11 or newer. From this directory:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

You can also run `python -m vendor_risk` from this directory without installing.

The API key is read from the environment variable `ANTHROPIC_API_KEY`. The tool does not load a `.env` file. It does not write the key to the output.

```bash
export ANTHROPIC_API_KEY="your key"
python -m vendor_risk assess \
  --vendor-docs samples/vendors/hollowbrook/ \
  --checklist samples/checklist.csv \
  --out out/
```

The default model is `claude-sonnet-5-5`. Pass `--model` to use another id.

`out/` and `.env` are listed in `.gitignore`.

## Mock and live

`--mock` runs the same retrieval and writes the same files, without calling the API and without a key. The local drafter only reads the retrieved text, and the same input always produces the same files.

A requirement is met when every part of it shows up in the retrieved text. Parts are split on the word and. If the requirement asks for a stated number of hours or days, the text has to contain a number. Vague phrases such as "timely manner" and "when appropriate" stay partial. If a section was retrieved but those checks fail, the rating is partial and the closest section is cited. If nothing was retrieved, the rating is missing and there is no citation.

On a live run, Claude rates the retrieved text. The mock does not, so the words can differ.

```bash
python -m vendor_risk assess \
  --vendor-docs samples/vendors/cedarfinch/ \
  --checklist samples/checklist.csv \
  --out out/ \
  --mock
```

That command prints:

```text
Vendor: cedarfinch
Overall: low risk
Met: 8
Partial: 0
Missing: 0
Need review: 0
```

```bash
python -m vendor_risk assess \
  --vendor-docs samples/vendors/hollowbrook/ \
  --checklist samples/checklist.csv \
  --out out/ \
  --mock
```

That command prints:

```text
Vendor: hollowbrook
Overall: high risk
Met: 5
Partial: 2
Missing: 1
Need review: 3
```

## Sample vendors

Both vendors are fictional. They are not real companies, and the files are not real vendor documents.

Cedarfinch is a made up company whose notes address the checklist: MFA for administrator and workforce access, encryption at rest and in transit, incident notice within a stated number of hours, backups and restore testing, a subprocessor list with changes communicated in advance, access reviews, vulnerabilities remediated within a stated number of days, and deletion of customer data when the contract ends.

Hollowbrook is a made up company with gaps in the notes. Incident notice is described as a timely manner when appropriate, with no number of hours. The backup notes do not mention restore testing. There is no subprocessor list.

The checklist covers those eight topics in plain language. It is not a control framework.

## Limits

A human still decides. The model sees the retrieved sections, not the rest of the folder, and it is told to use only that text. The tool does not approve a vendor. It only reads the documents the vendor provided. It does not fetch anything from the web. Check the cited section before you rely on a row. A met rating means the retrieved text appears to cover the requirement. It is not an audit.

## Demo (real run)

TODO

## Tests

```bash
pip install -e ".[dev]"
pytest
```

GitHub Actions runs those tests on push and on pull request. The workflow does not use secrets.
