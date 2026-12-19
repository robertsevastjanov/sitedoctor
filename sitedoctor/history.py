"""Compare two SiteDoctor JSON reports of the same site: what was fixed, what is new, what is still open.

Problems are matched by a stable key (the check name, or the issue code for page checks), never by the
summary text: "3 of 10 links broken" and "2 of 10 links broken" are the same open problem.
"""
from __future__ import annotations

from .checks import ORDER
from .safety import normalise_url

PROBLEM = ("warn", "fail")


def problems(report: dict) -> dict[str, dict]:
    """Every warning or failure in a report, keyed so that two runs can be compared."""
    out: dict[str, dict] = {}

    def add(key, status, text):
        if status in PROBLEM and (key not in out or ORDER[status] > ORDER[out[key]["status"]]):
            out[key] = {"status": status, "text": text}

    for f in report.get("findings", []):
        issues = (f.get("data") or {}).get("issues")
        if issues:
            for i in issues:
                add(i["code"], i["status"], i["text"])
        else:
            add(f["check"], f["status"], f["summary"])
    return out


def _same_site(a: str, b: str) -> bool:
    try:
        return normalise_url(a).rstrip("/") == normalise_url(b).rstrip("/")
    except ValueError:
        return a == b


def compare(earlier: dict, current: dict) -> dict:
    """Raises ValueError when the earlier file is not a SiteDoctor report or is for another address."""
    if not isinstance(earlier, dict) or not isinstance(earlier.get("findings"), list) or "target" not in earlier:
        raise ValueError("the earlier file is not a SiteDoctor JSON report (made with --json)")
    if not _same_site(str(earlier["target"]), str(current["target"])):
        raise ValueError(f"the earlier report is for {earlier['target']}, this check is for {current['target']}")
    old, new = problems(earlier), problems(current)
    pick = lambda src, keys: [{"key": k, **src[k]} for k in sorted(keys, key=lambda k: (-ORDER[src[k]["status"]], k))]
    return {"since": earlier.get("checked", "an earlier run"),
            "fixed": pick(old, old.keys() - new.keys()),
            "new": pick(new, new.keys() - old.keys()),
            "open": pick(new, new.keys() & old.keys())}
