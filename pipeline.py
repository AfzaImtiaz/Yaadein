"""Command-line entry point for curating a local folder of photos."""
from api.app.pipeline import main


if __name__ == "__main__":
    raise SystemExit(main())
