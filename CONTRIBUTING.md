# Contributing to Monobot

1. Fork and clone the repository.
2. Run `bash install.sh` to create `.venv` and install dependencies.
3. Run tests and JS syntax checks before opening a PR:
   ```bash
   for f in public/js/*.js public/sw.js; do node --check "$f"; done
   .venv/bin/python -m pytest -v
   ```
4. Keep UI chrome **100% free of emojis** — add crisp `1.65px` stroke monochrome SVGs to `public/js/icons.js`.
5. Never commit `data/`, `*.db`, `.env`, or `*.key` files.
