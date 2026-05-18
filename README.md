# Repo Health Scanner

Python script that scans a GitHub repo URL or local project path and generates a styled PDF health report.

## Run

```bash
python3 -m pip install -r requirements.txt
python3 repo_health_scanner.py
```

The script asks for:

- GitHub repo URL like `https://github.com/user/repo`
- Or local path like `/Users/apple/Desktop/my-project`

It checks:

- README
- `.gitignore`
- dependency file
- LICENSE
- `.env.example`
- tests folder
- large files
- TODO / FIXME comments
- possible committed secrets
- project size

The PDF is saved in `output/`.
