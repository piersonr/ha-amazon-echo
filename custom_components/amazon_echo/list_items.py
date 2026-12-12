"""Read and write one item through the pinned Echo client's list transport."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from amazon_echo import AmazonEchoClient, AmazonEchoResponseError, ListItem


def is_item_not_found(error: AmazonEchoResponseError, item_id: str) -> bool:
    """Check whether Alexa identified this exact item in a not-found response."""
    if error.status != 404:
        return False
    try:
        response = json.loads(error.body)
    except json.JSONDecodeError:
        return False
    return (
        isinstance(response, dict)
        and response.get("errorType") == "ItemNotFoundException"
        and response.get("errorMessage") == f"ItemId={item_id}"
    )


def _item_path(list_id: str, item_id: str | None = None) -> str:
    path = f"/{quote(list_id, safe='')}/items"
    return path if item_id is None else f"{path}/{quote(item_id, safe='')}"


def _list_item(record: Any, *, item_id: str | None = None) -> ListItem | None:
    """Return a complete, versioned record or leave reconciliation to the caller."""
    if not isinstance(record, dict):
        return None
    ident, name, status, version = (
        record.get(key) for key in ("itemId", "itemName", "itemStatus", "version")
    )
    if isinstance(version, str) and version.isdecimal():
        try:
            version = int(version)
        except ValueError:
            return None
    if (
        not isinstance(ident, str)
        or not ident
        or (item_id is not None and ident != item_id)
        or not isinstance(name, str)
        or status not in ("ACTIVE", "COMPLETE")
        or type(version) is not int
        or version < 1
    ):
        return None
    return ListItem(
        id=ident, name=name, completed=status == "COMPLETE", version=version
    )


async def async_get_item(
    client: AmazonEchoClient, list_id: str, item_id: str
) -> ListItem | None:
    """Fetch just the referenced item, including its current write version."""
    response = await client._lists("POST", f"{_item_path(list_id, item_id)}/fetch")
    record = response.get("itemInfo") if isinstance(response, dict) else None
    return _list_item(record, item_id=item_id)


async def async_add_item(
    client: AmazonEchoClient, list_id: str, name: str
) -> ListItem | None:
    """Add one item and use the record Amazon returns for that write."""
    response = await client._lists(
        "POST",
        _item_path(list_id),
        json={"items": [{"itemType": "KEYWORD", "itemName": name}]},
    )
    if not isinstance(response, dict):
        return None
    records = response.get("itemInfoList")
    if isinstance(records, list) and len(records) == 1:
        return _list_item(records[0])
    if response.get("failures") and not records:
        raise AmazonEchoResponseError(body="Amazon rejected the new list item")
    return None


async def async_update_item(
    client: AmazonEchoClient,
    list_id: str,
    item: ListItem,
    *,
    name: str | None,
    completed: bool | None,
) -> ListItem | None:
    """Update one item and retain the version from Amazon's response."""
    updates = []
    if name is not None:
        updates.append({"type": "itemName", "value": name})
    if completed is not None:
        updates.append(
            {"type": "itemStatus", "value": "COMPLETE" if completed else "ACTIVE"}
        )
    if not updates:
        return item
    response = await client._lists(
        "PUT",
        _item_path(list_id, item.id),
        params={"version": str(item.version)},
        json={"itemAttributesToUpdate": updates, "itemAttributesToRemove": []},
    )
    record = response.get("itemInfo") if isinstance(response, dict) else None
    updated = _list_item(record, item_id=item.id)
    if updated is None or (completed is not None and updated.completed != completed):
        return None
    return updated
