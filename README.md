# LexFlow

LexFlow is an open-source legal review workbench for rule-pack driven contract checks, report generation, and Word-based redline output.

This repository is the sanitized open-source edition:

- No API keys
- No runtime database
- No uploaded source contracts
- No real customer contract text

## Features

- Upload `.docx`, `.txt`, `.md` contracts
- Import custom rule packs from `CSV` or `JSON`
- Run contract review with either:
  - a selected rule pack
  - no rule pack, using built-in LLM review skills
- Generate structured review reports
- Export Word review reports
- Export Word revised contracts with comments and suggested edits
- Optional access-password protection for shared demos

## Quick Start

### 1. Install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Start the app

```bash
python3 scripts/run_legal_platform.py
```

Open:

```text
http://127.0.0.1:8010
```

### 3. Optional: enable access password

```bash
LEXFLOW_ACCESS_PASSWORD='change-me' python3 scripts/run_legal_platform.py
```

## Demo Seed Data

The repository ships with a fictional service contract and a fictional rule pack under `data/seed/`.

If you want to regenerate those demo seeds:

```bash
python3 scripts/build_legal_platform_seed.py
```

## Model Configuration

LexFlow supports OpenAI-compatible `chat/completions` providers. Configure model access from the web UI:

- Provider label
- Base URL
- Model
- API key

The open-source repository does not ship with any preconfigured credentials.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Project Layout

- `legal_agent_platform/`: app code
- `scripts/`: local run and seed build scripts
- `tests/`: regression tests
- `data/seed/`: fictional demo data

## Security Note

Do not commit:

- `data/runtime/`
- `data/user/`
- any real contracts
- any API keys

## License

MIT
