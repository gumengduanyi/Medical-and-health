"""Audit the document index; --apply explicitly syncs documents and removes legacy personal vectors."""
import argparse
import json
import logging


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Apply the audit; stop all old AI writers before using this option')
    parser.add_argument('--confirm-legacy-writers-stopped', action='store_true',
                        help='Confirm all API processes running the old indexing policy are stopped or upgraded')
    args = parser.parse_args(argv)
    if args.apply and not args.confirm_legacy_writers_stopped:
        parser.error('--apply requires --confirm-legacy-writers-stopped; do not migrate while old APIs can recreate private vectors')
    from app.services.ai.rag_service import build_corpus
    from app.services.ai.vector_service import reconcile_documents

    # Read current database approvals first. A database outage must never look like an empty corpus.
    try:
        chunks = build_corpus()
        result = reconcile_documents(chunks, apply=args.apply)
    except Exception as exc:
        logging.error('Document index maintenance failed (%s); inspect service health before retrying', type(exc).__name__, exc_info=True)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
