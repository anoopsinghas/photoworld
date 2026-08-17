from collections import defaultdict


def group_duplicates(photos: list[dict]) -> dict:
    """Split rows into two duplicate buckets.

    - exact: same sha256 across >1 row (rare with UNIQUE, kept as audit).
    - suspected: same size + same normalized filename, but >1 distinct sha256.
    """
    by_sha: dict[str, list[dict]] = defaultdict(list)
    by_size_name: dict[tuple[int, str], list[dict]] = defaultdict(list)

    for p in photos:
        by_sha[p["sha256"]].append(p)
        key = (p["size_bytes"], p["original_filename"].lower())
        by_size_name[key].append(p)

    exact = [
        {"key": sha, "photos": rows}
        for sha, rows in by_sha.items()
        if len(rows) > 1
    ]

    suspected = []
    for (size, name), rows in by_size_name.items():
        distinct_shas = {r["sha256"] for r in rows}
        if len(rows) > 1 and len(distinct_shas) > 1:
            suspected.append({"size": size, "filename": name, "photos": rows})

    return {"exact": exact, "suspected": suspected}
