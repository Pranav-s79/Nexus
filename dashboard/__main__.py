import argparse

from dashboard.server import serve

parser = argparse.ArgumentParser(description="NEXUS local research dashboard")
parser.add_argument("--port", type=int, default=8765)
parser.add_argument("--no-scan", action="store_true", help="skip artifact ingestion at startup")
args = parser.parse_args()
serve(args.port, scan=not args.no_scan)
