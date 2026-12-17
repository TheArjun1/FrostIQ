# Contributing
1. Fork, then create a branch: `git checkout -b feat/short-name`.
2. Make a focused change with tests. Never commit secrets, certificates or `config.h`.
3. Run `python -m unittest discover -s tests` and `node --check web/app.js`.
4. Use clear commit messages (`feat:`, `fix:`, `docs:`, `test:`) and open a pull request.

Rules of the project: label simulated data, never invent test results or metrics, keep a human in charge of resolving incidents.
