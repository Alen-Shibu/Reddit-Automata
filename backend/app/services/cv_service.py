import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.models import CVProfile
from app.intelligence.cv_parser import make_profile
from app.security.encryption import encrypt_bytes, encrypt_text


def import_cv(session: Session, name: str, filename: str, file_bytes: bytes) -> CVProfile:
    if not name.strip():
        raise ValueError("CV name cannot be empty.")
    if Path(filename).suffix.lower() != ".pdf":
        raise ValueError("Only PDF CVs are supported.")
    if len(file_bytes) > 10 * 1024 * 1024:
        raise ValueError("CV files must be 10 MB or smaller.")
    if session.scalar(select(CVProfile).where(CVProfile.name == name.strip())):
        raise ValueError("A CV with that name already exists.")

    import pymupdf

    try:
        document = pymupdf.open(stream=file_bytes, filetype="pdf")
        text = "\n".join(page.get_text("text") for page in document).strip()
        document.close()
    except Exception as error:
        raise ValueError("That file could not be read as a PDF.") from error
    if not text:
        raise ValueError("This PDF has no selectable text. Scanned PDFs need OCR before import.")

    storage = get_settings().path_from_root(get_settings().cv_storage_dir)
    storage.mkdir(parents=True, exist_ok=True)
    file_number = len(session.scalars(select(CVProfile)).all()) + 1
    file_path = storage / f"cv-{file_number}.pdf.enc"
    file_path.write_bytes(encrypt_bytes(file_bytes))
    profile_data = make_profile(text)
    row = CVProfile(
        name=name.strip(),
        encrypted_file_path=str(file_path.relative_to(get_settings().path_from_root("."))),
        encrypted_profile=encrypt_text(json.dumps(profile_data, ensure_ascii=False)),
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row

