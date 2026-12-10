# Voice logger

- Python 3.11+; run `python bot.py` from a virtual environment.
- Keep this a small, single-server bot. Use standard-library SQLite and unittest.
- `bot.py` handles Discord/config/log formatting; `storage.py` handles atomic session transitions.
- Record sessions before sending Discord messages. Do not invent join/leave times for missed events.
- Never print tokens, read real `.env` values into tool output, or commit `.env` and `data/`.
- Test changes with `python -m unittest discover -s tests -v` and `python -m pip check`.
- No dashboard, slash commands, audio recording, ORM, or extra services unless requested.
