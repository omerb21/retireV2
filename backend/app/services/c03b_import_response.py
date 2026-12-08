"""Response-only projection. Never modify source links, audit or parser facts."""

_DETAIL_CODES = frozenset({"source_xml_fact", "severance_source_ambiguity"})


def compact_batch_diagnostics(products, diagnostics):
    """Omit new C-03B details only when an identical copy is in this response.

    Match account identity AND checksum, not filename or monetary value.
    A replay of an old import can have new parser facts absent from persisted
    history; keep those facts in the batch diagnostics in that case.
    Keep a compact unresolved warning for existing batch-only consumers.
    All legacy diagnostics, ordering and envelope fields remain unchanged.
    """
    history = {}
    for product in products:
        for source in product.get("source_history", []):
            key = (product["source_identity"], source["checksum"])
            detail = [d for d in source["diagnostics"] if d.get("code") in _DETAIL_CODES]
            history.setdefault(key, []).append(detail)
    result = []
    for entry in diagnostics:
        items = entry["diagnostics"]
        detail = [d for d in items if d.get("code") in _DETAIL_CODES]
        key = (entry["source_identity"], entry["checksum"])
        if detail and detail in history.get(key, []):
            compact = []
            for item in items:
                if item.get("code") not in _DETAIL_CODES:
                    compact.append(item)
                elif item.get("code") == "severance_source_ambiguity" and item.get("unresolved") is True:
                    compact.append({"code": item["code"], "unresolved": True})
            result.append({**entry, "diagnostics": compact})
        else:
            result.append(entry)
    return result
