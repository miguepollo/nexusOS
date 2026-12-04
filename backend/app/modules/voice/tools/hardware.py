from __future__ import annotations

PARTS = ("cpu", "memory", "gpu", "disks", "temperatures")


def part(sample: dict, name: str) -> dict:
    if name == "disks":
        return {"disks": sample.get("disks") or []}
    if name == "temperatures":
        return {"temperatures": sample.get("temperatures") or []}
    return {name: sample.get(name)}
