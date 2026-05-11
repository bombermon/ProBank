from typing import Any, Dict, List, Set

ALLOWED_PRIORITY = frozenset({"low", "medium", "high", "critical"})


def normalize_proposed_items(
    raw_items: List[Any], valid_user_ids: Set[int], max_items: int = 25
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not isinstance(raw_items, list):
        return out
    for it in raw_items[:max_items]:
        if not isinstance(it, dict):
            continue
        title = (it.get("title") or "").strip()[:300]
        if not title:
            continue
        desc = (it.get("description") or "").strip()[:8000]
        pr = str(it.get("priority") or "medium").lower()
        if pr not in ALLOWED_PRIORITY:
            pr = "medium"
        aid = it.get("assignee_id")
        if aid is not None and aid != "":
            try:
                aid_i = int(aid)
                aid = aid_i if aid_i in valid_user_ids else None
            except (TypeError, ValueError):
                aid = None
        else:
            aid = None
        out.append(
            {
                "title": title,
                "description": desc,
                "priority": pr,
                "assignee_id": aid,
            }
        )
    return out
