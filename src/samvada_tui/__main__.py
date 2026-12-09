from __future__ import annotations
import argparse
import os

from .app import SamvadaTui


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="samvada-tui", description="samvada text UI (needs a running samvada core)")
    p.add_argument("--url", default=os.environ.get("SAMVADA_URL", "http://127.0.0.1:8000"), help="API address of the core")
    p.add_argument("--token", default=os.environ.get("SAMVADA_TOKEN"), help="access token (or env SAMVADA_TOKEN)")
    a = p.parse_args(argv)
    SamvadaTui(a.url, a.token).run()


if __name__ == "__main__":
    main()
