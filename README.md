# Healthcare ETL Demo

A portfolio project demonstrating how a Python pipeline can synchronize fictional clinical records between relational databases. Inspired by my healthcare software development experience, it is a new educational implementation with a made-up schema and synthetic data. It is not employer code.

## What it does

- Extracts encounters, observations, and hierarchical samples from a fictional source.
- Detects changed encounters using a timestamp checkpoint.
- Generates consistent sample labels and validates parent-child relationships.
- Loads related records into a target database with SQL upserts.
- Commits changes and the checkpoint together, rolling back if validation fails.

```mermaid
flowchart LR
    A[Synthetic source database] --> B[Extract changed encounters]
    B --> C[Validate and transform]
    C --> D[Target database]
    D --> E[Transaction checkpoint]
```

## Run locally

Requires Python 3.10 or later. No external packages, database server, or credentials needed.

```bash
python etl.py demo
python etl.py sync
python -m unittest discover -s tests -v
```

Example output from a first demo run:

```text
Synthetic source ready.
Records processed: {'encounters': 2, 'observations': 2, 'samples': 4}
Sample labels: ['C01', 'C01.01', 'C01.01.01', 'C01']
```

Run the sync again to demonstrate repeat-safe upserts. The inclusive timestamp boundary intentionally reprocesses records at the checkpoint, but primary keys prevent duplicates.

## Project files

- `etl.py`: schemas, synthetic data generator, transformation, loader, command-line interface.
- `tests/test_etl.py`: repeat runs, incremental changes, and transactional rollback.
- `.gitignore`: excludes local databases, environments, and generated CSVs.

## Scope and privacy

This local SQLite-to-SQLite demo illustrates concepts used in larger SQL Server/PostgreSQL systems without requiring infrastructure. It does not claim production readiness or use actual healthcare records. It assumes monotonically increasing source timestamps, does not synchronize hard deletes, and is designed for small datasets. It is not intended for clinical use. Future extensions include PostgreSQL, structured logging, larger-volume tests, and scheduling.

Do not upload real patient data, database credentials, employer notebooks, screenshots, or proprietary schema or code to a public repository.
