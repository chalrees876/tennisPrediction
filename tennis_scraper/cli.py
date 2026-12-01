"""Command line entry point: ``python -m tennis_scraper``."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .client import TennisAbstractClient
from .scrape import scrape
from .storage import save


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Scrape ATP players and their matches from tennisabstract.com "
                    "into DataFrames saved as CSV (or Parquet).")
    parser.add_argument("--min-rank", type=int, default=1,
                        help="best ranking to include (default 1)")
    parser.add_argument("--max-rank", type=int, default=None,
                        help="worst ranking to include (default: every ranked player)")
    parser.add_argument("--player", action="append", dest="slugs", metavar="SLUG",
                        help="scrape only this player, e.g. JannikSinner (repeatable)")
    parser.add_argument("--out", default="data", help="output folder (default data/)")
    parser.add_argument("--format", choices=["csv", "parquet"], default="csv")
    parser.add_argument("--delay", type=float, default=5.0,
                        help="seconds between requests (default 5; raised automatically if rate limited)")
    parser.add_argument("--refresh", action="store_true",
                        help="re-download player pages already in the cache")
    parser.add_argument("--no-cache", action="store_true", help="don't cache raw pages")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

    out = Path(args.out)
    client = TennisAbstractClient(cache_dir=None if args.no_cache else out / "raw",
                                  delay=args.delay)
    data = scrape(client, min_rank=args.min_rank, max_rank=args.max_rank,
                  slugs=args.slugs, refresh=args.refresh)
    paths = save(data, out, fmt=args.format)
    for name, path in paths.items():
        rows = len(data.frames()[name])
        logging.info("wrote %s (%d rows)", path, rows)


if __name__ == "__main__":
    main()
