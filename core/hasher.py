import hashlib
import json
from typing import Any


def canonical_serialize(data: Any) -> str:
    return json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def hash_value(value: Any) -> str:
    serialized = canonical_serialize(value)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def compute_node_signature(
    node_id: str,
    operation: str,
    params: dict[str, Any],
    source_output_hashes: dict[str, str],
) -> str:
    ordered_sources = {
        source_id: source_output_hashes[source_id]
        for source_id in sorted(source_output_hashes.keys())
    }
    manifest = {
        "node_id": node_id,
        "operation": operation,
        "params": params,
        "sources": ordered_sources,
    }
    return hash_value(manifest)