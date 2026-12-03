"""Collection statistics from Input/config.txt and Input/keys.txt."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lib.signatures import Model

CONFIG_FILE = Path("Input/config.txt")
KEYS_FILE = Path("Input/keys.txt")


@dataclass
class Stats:
    servers: list            # server counts tested
    volumes: dict            # concept -> list of document counts (one per volume)
    sizes: dict              # attribute -> size in bytes


def load_stats(config: Path | str = CONFIG_FILE, keys: Path | str = KEYS_FILE) -> Stats:
    servers, volumes, section = [], {}, None
    for line in Path(config).read_text(encoding="utf-8").splitlines():
        cols = line.split()
        if not cols:
            continue
        if len(cols) == 1:
            section = cols[0]
        elif section == "Servers":
            servers = [int(x) for x in cols[1:]]
        elif section == "Data":
            nums = [int(x) for x in cols[1:]]
            if len(nums) == 2:  # a range: min to max, one volume per power of 10
                lo, hi = nums
                nums = []
                while lo <= hi:
                    nums.append(lo)
                    lo *= 10
            volumes[cols[0]] = nums

    sizes = {}
    for line in Path(keys).read_text(encoding="utf-8").splitlines():
        if line.strip():
            name, size, *_ = line.strip().split(",")
            sizes[name] = int(size)
    return Stats(servers, volumes, sizes)


def counts_at(stats: Stats, step: int) -> dict:
    """Document count per concept for a volume step.

    The concept given as a range sets the scale; the others grow in proportion,
    as CostCalculation.jar does.
    """
    ranged = [v for v in stats.volumes.values() if len(v) > 1]
    factor = ranged[0][min(step, len(ranged[0]) - 1)] / ranged[0][0] if ranged else 1
    return {c: v[min(step, len(v) - 1)] if len(v) > 1 else v[0] * factor
            for c, v in stats.volumes.items()}


def doc_size(fields: list, entity: str, counts: dict, sizes: dict) -> float:
    total = 0.0
    for f in fields:
        if isinstance(f, str):
            total += sizes.get(f, 0)
        else:
            # a list holds on average N(nested) / N(parent) documents, a single document holds one
            n = counts[f.entity] / counts[entity] if f.multiplicity == "list" else 1
            total += n * doc_size(f.fields, f.entity, counts, sizes)
    return total


def model_stats(model: Model, stats: Stats, step: int = 0) -> list[dict]:
    counts = counts_at(stats, step)
    rows = []
    for c in model.collections:
        for i, part in enumerate(c.parts):
            size = doc_size(part, c.name, counts, stats.sizes)
            rows.append({
                "Collection": c.name,
                "Part": i + 1,
                "Documents": counts[c.name],
                "Doc size (B)": round(size, 1),
                "Volume (GB)": counts[c.name] * size / 1e9,
            })
    return rows


# --------------------------------------------------------------------------
# Extra statistics: copies of each concept, nested lists, the 16 MB limit,
# and "what if" overrides of row counts and attribute sizes.
# --------------------------------------------------------------------------
MONGO_LIMIT = 16 * 1024 * 1024  # largest BSON document MongoDB accepts


def with_overrides(stats: Stats, counts: dict | None = None, sizes: dict | None = None) -> Stats:
    """Copy of stats with other base row counts and/or attribute sizes.

    counts gives the first-volume row count of a concept; a concept given as a
    range keeps its x10 steps from the new start.
    """
    volumes = {}
    for c, v in stats.volumes.items():
        new = (counts or {}).get(c)
        volumes[c] = [x * new / v[0] for x in v] if new and v[0] else list(v)
    return Stats(stats.servers, volumes, {**stats.sizes, **(sizes or {})})


def _places(fields, entity, parent_docs, where, counts, out, kind):
    """Walk one document shape and record every place a concept is stored."""
    attrs = [f for f in fields if isinstance(f, str)]
    out.append({"entity": entity, "where": where, "kind": kind, "stored": parent_docs, "attributes": attrs})
    for f in fields:
        if isinstance(f, str):
            continue
        per_parent = counts[f.entity] / counts[entity] if f.multiplicity == "list" else 1
        _places(f.fields, f.entity, parent_docs * per_parent, f"{where} › {f.entity}", counts, out, f.multiplicity)


def concept_copies(model: Model, stats: Stats, step: int = 0) -> list[dict]:
    """Where each concept is stored, how many times, and how much it weighs there."""
    counts = counts_at(stats, step)
    places = []
    for c in model.collections:
        for i, part in enumerate(c.parts):
            where = c.name if len(c.parts) == 1 else f"{c.name} (part {i + 1})"
            _places(part, c.name, counts[c.name], where, counts, places, "collection")
    rows = []
    for p in places:
        own = sum(stats.sizes.get(a, 0) for a in p["attributes"])
        real = counts[p["entity"]]
        rows.append({
            "Concept": p["entity"],
            "Stored in": p["where"],
            "As": p["kind"],
            "Stored copies": p["stored"],
            "Real entities": real,
            "Duplication": p["stored"] / real if real else 0,
            "Bytes": p["stored"] * own,
        })
    return rows


def nesting(model: Model, stats: Stats, step: int = 0) -> list[dict]:
    """Every nested concept: average items per parent document and their weight."""
    counts = counts_at(stats, step)
    rows = []

    def walk(fields, entity, where):
        for f in fields:
            if isinstance(f, str):
                continue
            items = counts[f.entity] / counts[entity] if f.multiplicity == "list" else 1
            one = doc_size(f.fields, f.entity, counts, stats.sizes)
            rows.append({
                "Nested": f.entity,
                "In": where,
                "As": f.multiplicity,
                "Items per parent doc": items,
                "Item size (B)": one,
                "Weight per parent doc (B)": items * one,
            })
            walk(f.fields, f.entity, f"{where} › {f.entity}")

    for c in model.collections:
        for part in c.parts:
            walk(part, c.name, c.name)
    return rows


def largest_document(model: Model, stats: Stats, step: int = 0) -> tuple[str, float]:
    """Heaviest average document of the model and its collection (part)."""
    best = ("", 0.0)
    for r in model_stats(model, stats, step):
        name = r["Collection"] + (f" (part {r['Part']})" if sum(
            x["Collection"] == r["Collection"] for x in model_stats(model, stats, step)) > 1 else "")
        if r["Doc size (B)"] > best[1]:
            best = (name, r["Doc size (B)"])
    return best
