"""
AWS Lambda handler for the infrarag-ingest function. It refuses every request and writes nothing.

Nothing triggers this function: it has no API route and no S3 event, only direct invocation.
It cannot index the runbooks, because the corpus is not in its package and a full build takes
longer than Lambda allows. It cannot add one file either: the index is several S3 objects with
no atomic swap, so concurrent updates could lose documents or leave a mix of two indexes.

Build the index offline instead:
- default local pipeline: scripts/build_local_index.py, then rebuild and deploy the ask image
- Bedrock mode: scripts/build_live_index.py --upload-s3

This file is deployed on its own, so import only the standard library here.
"""

from typing import Any


class IngestNotSupportedError(RuntimeError):
    """Raised instead of returned, so Lambda reports the invocation as failed."""


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    raise IngestNotSupportedError(
        "Nothing was indexed and the existing index is unchanged. This function does not ingest. "
        "Build the index offline with scripts/build_local_index.py (then redeploy the ask image), "
        "or with scripts/build_live_index.py --upload-s3 for Bedrock mode."
    )
