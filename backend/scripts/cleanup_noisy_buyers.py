# backend/scripts/cleanup_noisy_buyers.py
"""
Removes known non-buyer noise rows (blogs, market report mills, B2B directories,
unconfirmed empty-URL rows, placeholder emails) and cleans HTML entities in company names.

Preview only (default):
    python backend/scripts/cleanup_noisy_buyers.py

Apply deletions & cleanups:
    python backend/scripts/cleanup_noisy_buyers.py --apply
"""
import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.db.models import Buyer  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services.smart_extractor import is_noise_domain  # noqa: E402


def main() -> None:
    apply = "--apply" in sys.argv
    to_delete = []
    to_fix = []

    with SessionLocal() as db:
        buyers = db.scalars(select(Buyer)).all()
        for b in buyers:
            reason = ""
            if b.website_url and is_noise_domain(b.website_url):
                reason = f"noise_domain:{b.canonical_domain}"
            elif not b.website_url and "not found" in (b.website_status or "").lower():
                reason = "unconfirmed_no_url"
            elif b.primary_email.lower() in ("musa@company.com",):
                reason = "placeholder_email"

            if reason:
                to_delete.append((b, reason))
                continue

            unescaped = html.unescape(b.company_name or "").replace("\xa0", " ").strip()
            if unescaped != b.company_name:
                to_fix.append((b, unescaped))
            if "non-contact" in (b.contact_page_url or "").lower() or "product-category" in (b.contact_page_url or "").lower():
                b.contact_page_url = ""
                if apply:
                    db.add(b)

        print(f"Found {len(to_delete)} noisy/unconfirmed row(s) and {len(to_fix)} HTML-entity name fix(es).")
        for b, r in to_delete:
            print(f"  [DELETE] #{b.id} {b.company_name} ({b.country}) — {r}")
        for b, new_name in to_fix:
            print(f"  [RENAME] #{b.id} {b.company_name!r} -> {new_name!r}")

        if apply:
            for b, _ in to_delete:
                db.delete(b)
            for b, new_name in to_fix:
                b.company_name = new_name
            db.commit()
            print("Applied cleanup successfully.")
        else:
            print("Dry run only. Re-run with --apply to commit changes.")


if __name__ == "__main__":
    main()
