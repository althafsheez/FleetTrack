# FleetTrack documentation

Start with [PROJECT.md](PROJECT.md).

| Document | Read it when you want to know |
|---|---|
| [PROJECT.md](PROJECT.md) | what the project is and how the rental workflow maps to the code |
| [CURRENT_STATE.md](CURRENT_STATE.md) | what is built, what is verified, what is missing, known issues |
| [ARCHITECTURE.md](ARCHITECTURE.md) | how the code is laid out and where to find something |
| [FEATURES.md](FEATURES.md) | what each feature writes to the database, and its accounting entries |
| [DATABASE.md](DATABASE.md) | database rules, the password column change, fixed ids, table links, what to verify |
| [TESTING.md](TESTING.md) | automated tests, frontend smoke tests, manual testing with SQL |
| [SETUP.md](SETUP.md) | running locally, settings, production deployment |
| [API.md](API.md) | every endpoint with its privilege (generated; run `python tools/generate_api_docs.py` in `FleetTrack Backend` after changing routes) |

When the code changes, update CURRENT_STATE.md and the relevant document, and regenerate API.md.
