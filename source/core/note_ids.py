"""Conservative reconciliation of alternate IDs observed in profile snapshots."""

import json
import re
from collections import defaultdict


def signature(note):
    nid = note.get("note_id", "")
    title = (note.get("title") or "").strip()
    kind = {"图文": "normal", "视频": "video", "图集": "video"}.get(
        note.get("type"), note.get("type")
    )
    if title and kind and re.fullmatch(r"[0-9a-f]{24}", nid):
        return (nid[:8], nid[16:20], title, kind)


def reconcile(notes, author, directory, progress=None, *, after_details=False):
    suspects = [n for n in notes if n["note_id"][8:16] == "00000002"]
    if not suspects or not author:
        return notes
    candidates = defaultdict(set)
    verified = set()

    def collect(rows):
        for row in rows:
            if row.get("detail_status") != "complete" or row.get("author_id") != author:
                continue
            nid = row["note_id"]
            verified.add(nid)
            if nid[8:16] == "00000000" and (key := signature(row)):
                candidates[key].add(nid)

    if after_details:
        collect(notes)
    for path in directory.glob("*/*.json"):
        if not path.name.startswith(author + "_"):
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            if doc["platform"] == "xiaohongshu" and doc["profile"]["user_id"] == author:
                collect(doc["notes"])
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue

    groups = defaultdict(list)
    for n in notes:
        if key := signature(n):
            groups[key].append(n)
    by_id = {n["note_id"]: n for n in notes}
    replacements = {}
    for row in suspects:
        old = row["note_id"]
        if old in verified:
            continue
        key = signature(row)
        matches = candidates.get(key, set())
        new = next(iter(matches)) if len(matches) == 1 else None
        if (
            not new
            or any(n["note_id"] not in (old, new) for n in groups[key])
            or (new in by_id and signature(by_id[new]) != key)
            or (
                after_details
                and (
                    new not in by_id
                    or by_id[new].get("detail_status") != "complete"
                    or row.get("detail_status") != "detail_unavailable"
                )
            )
        ):
            if progress:
                progress(f"疑似异号笔记 {old}，证据不足，保留原记录")
            continue
        if progress:
            progress(f"按同作者已验证详情核对笔记 ID：{old} → {new}")
        if new in by_id:
            replacements[old] = by_id[new]
        else:
            # An access token belongs to the returned ID, never transplant it.
            clean = dict(row, note_id=new)
            clean.pop("xsec_token", None)
            clean.pop("xsec_source", None)
            replacements[old] = clean
    result = {}
    for row in notes:
        item = replacements.get(row["note_id"], row)
        result.setdefault(item["note_id"], item)
    return list(result.values())
