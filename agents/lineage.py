"""Versioned content binding between file-producing agents."""

from pathlib import Path
import hashlib


def sha(file):
    with Path(file).open("rb") as stream:
        return (
            hashlib.file_digest(stream, "sha256").hexdigest()
            if hasattr(hashlib, "file_digest")
            else hashlib.sha256(stream.read()).hexdigest()
        )


def require(file, expected):
    if expected and (not Path(file).is_file() or sha(file) != expected):
        raise ValueError(
            f"Stale {Path(file).name}. Recreate the upstream run and its linked evidence."
        )


def verify(report, folder, models=None, processed=None, evaluation=None):
    lineage = report.get("lineage") or {}
    if not lineage:
        return "legacy"
    if lineage.get("version") != 1 or lineage["forecast_run_id"] != report["job_id"]:
        raise ValueError("Incompatible forecast lineage")
    for base, files in [
        (folder, lineage["outputs"]),
        (models, lineage["models"]),
        (processed, lineage["inputs"]),
    ]:
        if base:
            for name, digest in files.items():
                if Path(name).name != name or not digest:
                    raise ValueError("Invalid artifact manifest")
                require(Path(base) / name, digest)
    if evaluation:
        require(Path(folder) / "report.json", evaluation.get("forecast_sha256"))
    return "verified"


def child_runs(report, folder, output):
    """Follow only child links bound to this run and exact group identity."""
    import json

    for item in report.get("grouped_forecasting", {}).get("groups", []):
        if (output / ".cancelled").exists():
            raise RuntimeError("Run cancelled")
        if item.get("status") != "completed" or not item.get("report_sha256"):
            continue
        slug = hashlib.sha256(
            json.dumps(item["key"], sort_keys=True).encode()
        ).hexdigest()[:24]
        if slug != item["id"]:
            raise ValueError("Invalid group identity")
        path = folder / "groups" / slug
        require(path / "report.json", item["report_sha256"])
        child = json.loads((path / "report.json").read_text(encoding="utf8"))
        if (
            child["lineage"]["group"] != item["key"]
            or child["job_id"] != report["job_id"] + "-" + slug
            or child["winner_model"] != item["model"]
        ):
            raise ValueError("Group lineage mismatch")
        yield item, path, output / "groups" / slug
