import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.database.session import SessionLocal, initialize_database
from app.services.cv_service import import_cv


parser = argparse.ArgumentParser(description="Encrypt and import a PDF CV locally.")
parser.add_argument("--name", required=True, help="A short name, for example Python CV")
parser.add_argument("--file", required=True, help="Path to a PDF file")
args = parser.parse_args()

initialize_database()
path = Path(args.file)
with SessionLocal() as session:
    profile = import_cv(session, args.name, path.name, path.read_bytes())
    print(f"Imported CV profile '{profile.name}' (ID {profile.id}). The stored file and profile are encrypted.")

