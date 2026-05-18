# Repo Health Scanner

A Python CLI that scans a GitHub repository or local project folder, scores its health, and exports a polished PDF report.

Repo Health Scanner is built for the moment right before you push, share, submit, or publish a repo. It helps catch missing project essentials, weak repo hygiene, oversized files, TODO noise, and possible committed secrets in one pass.

## Why It’s Useful

Developers often share repositories that still have:

- missing `LICENSE`, `README`, or test folders
- `TODO` / `FIXME` comments left in important files
- large files that should not be committed
- `.env` or secret-like values exposed by mistake
- poor repo structure for hiring, clients, or open-source release

This tool gives a quick health snapshot in the terminal and a clean PDF report you can keep, send, or review before publishing.

## Features

- scan a GitHub repo URL or local folder path
- generate a repository health score out of 100
- export a styled PDF report
- show a better-looking CLI summary
- highlight missing project essentials
- detect TODO / FIXME comments
- flag possible committed secrets
- report large files and project size
- show repo metadata and git hygiene checks
- include recommendations for cleanup

## Checks Performed

- `README`
- `.gitignore`
- dependency manifest such as `requirements.txt`, `package.json`, `pyproject.toml`
- `LICENSE`
- `.env.example` or `.env.sample`
- tests folder
- large files over threshold
- TODO / FIXME comments
- possible secrets or API keys
- file count and project size
- binary file count
- source-to-test ratio
- `.env` ignore coverage
- build/cache ignore coverage
- lockfile presence

## PDF Report Includes

- overall health score
- score breakdown by category
- repository metadata
- checklist results
- project metrics
- missing items
- warnings
- recommended next steps
- large file summary
- TODO hotspot files
- secret summary
- detailed findings tables

## Example Result

```text
Repository Health Score: 78/100

Missing:
- LICENSE
- .env.example
- Tests folder

Warnings:
- 3 TODO/FIXME comments found
- 1 possible secret detected
```

## How It Works

1. Run the script.
2. Paste a GitHub repository URL or local folder path.
3. The tool scans structure, files, comments, and secret patterns.
4. A terminal summary is shown immediately.
5. A full PDF report is saved in `output/`.

## Installation

```bash
python3 -m pip install -r requirements.txt
```

## Usage

```bash
python3 repo_health_scanner.py
```

When prompted, enter one of these:

```text
https://github.com/user/repository
/Users/apple/Desktop/my-project
```

## Output

Generated reports are saved in:

```text
output/
```

Example:

```text
output/my-project-health-report.pdf
```

## Tech Stack

- Python 3
- ReportLab

## Ideal Use Cases

- checking a repo before pushing to GitHub
- reviewing student or internship projects
- cleaning up portfolio repositories
- auditing repos before sending to recruiters or clients
- doing quick internal repo hygiene checks

## Project Goal

The goal is simple: help developers know whether a repository is clean, safe, and presentable before sharing it.
