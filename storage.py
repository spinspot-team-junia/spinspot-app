"""Storage helpers (Azure Storage, one account, two services).

- Table "machines": one entity per machine (PartitionKey = room, RowKey = machine id)
  holding when its current cycle ends and who started it.
- Table "cycles": append-only log, one entity per started cycle (PartitionKey = date).
- Blob container "reports": usage report JSON written by the hourly reporter job.

Azure access uses the managed identity (no key). If STORAGE_ACCOUNT_NAME is not set
(local dev, tests), everything is kept in memory.
"""

import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

ACCOUNT = os.environ.get("STORAGE_ACCOUNT_NAME", "")
CONTAINER = os.environ.get("REPORTS_CONTAINER", "reports")
MACHINES_TABLE = os.environ.get("MACHINES_TABLE", "machines")
CYCLES_TABLE = os.environ.get("CYCLES_TABLE", "cycles")
LOCAL_TZ = ZoneInfo("Europe/Paris")

_credential = None
_tables = {}


class MachineBusy(Exception):
    """The machine is already running (or someone started it a split second earlier)."""


def enabled():
    return bool(ACCOUNT)


def now():
    return datetime.now(timezone.utc)


def _cred():
    # DefaultAzureCredential picks the user-assigned managed identity
    # through the AZURE_CLIENT_ID environment variable. No key, no secret.
    global _credential
    if _credential is None:
        from azure.identity import DefaultAzureCredential

        _credential = DefaultAzureCredential()
    return _credential


def _container():
    from azure.storage.blob import BlobServiceClient

    url = f"https://{ACCOUNT}.blob.core.windows.net"
    return BlobServiceClient(url, credential=_cred()).get_container_client(CONTAINER)


def _table(name=MACHINES_TABLE):
    if name not in _tables:
        from azure.data.tables import TableServiceClient

        url = f"https://{ACCOUNT}.table.core.windows.net"
        service = TableServiceClient(endpoint=url, credential=_cred())
        _tables[name] = service.create_table_if_not_exists(name)
    return _tables[name]


# ---------------- Blob: usage reports ----------------

_memory_report = {"data": None}


def save_report(data):
    """Write latest.json + a dated copy (history/ is tiered by lifecycle rules)."""
    if not enabled():
        _memory_report["data"] = data
        return
    body = json.dumps(data)
    container = _container()
    container.upload_blob("latest.json", body, overwrite=True)
    container.upload_blob(f"history/{now():%Y/%m/%d/%H%M}.json", body, overwrite=True)


def load_report():
    """Return the latest usage report, or None."""
    if not enabled():
        return _memory_report["data"]
    try:
        return json.loads(_container().download_blob("latest.json").readall())
    except Exception as exc:  # not generated yet, network, permissions...
        log.warning("Could not read report: %s", exc)
        return None


# ---------------- Table: cycle log ----------------

_memory_cycles = []


def log_cycle(room, machine_id, minutes):
    local = now().astimezone(LOCAL_TZ)
    row = {"room": room, "machine": machine_id, "minutes": minutes, "hour": local.hour}
    if not enabled():
        with _lock:
            _memory_cycles.append({**row, "date": local.date()})
        return
    try:
        _table(CYCLES_TABLE).create_entity(
            {
                "PartitionKey": local.strftime("%Y-%m-%d"),
                "RowKey": f"{room}-{machine_id}-{local:%H%M%S%f}",
                **row,
            }
        )
    except Exception as exc:  # the cycle itself is already started; the log is best effort
        log.warning("Could not log cycle: %s", exc)


def recent_cycles(days):
    """Cycles of the last `days` days: [{"room", "machine", "minutes", "hour"}, ...]."""
    today = now().astimezone(LOCAL_TZ).date()
    dates = [(today - timedelta(days=i)) for i in range(days)]
    if not enabled():
        with _lock:
            return [c for c in _memory_cycles if c["date"] in dates]
    table = _table(CYCLES_TABLE)
    result = []
    for d in dates:
        query = "PartitionKey eq @day"
        for e in table.query_entities(query, parameters={"day": d.strftime("%Y-%m-%d")}):
            result.append(
                {
                    "room": e["room"],
                    "machine": e["machine"],
                    "minutes": e["minutes"],
                    "hour": e["hour"],
                }
            )
    return result


# ---------------- Machine state ----------------

_memory = {}  # (room, machine) -> {"ends_at": datetime, "program": str}
_lock = threading.Lock()


def _is_running(ends_at):
    return ends_at is not None and ends_at > now()


def get_room_state(room):
    """Return {machine_id: {"ends_at": datetime, "program": str}} for running machines."""
    if not enabled():
        with _lock:
            return {
                mid: dict(v)
                for (r, mid), v in _memory.items()
                if r == room and _is_running(v["ends_at"])
            }
    state = {}
    for entity in _table().query_entities("PartitionKey eq @room", parameters={"room": room}):
        ends_at = datetime.fromisoformat(entity["ends_at"]) if entity.get("ends_at") else None
        if _is_running(ends_at):
            state[entity["RowKey"]] = {
                "ends_at": ends_at,
                "program": entity.get("program", ""),
                "started_by": entity.get("started_by", ""),
                "started_by_name": entity.get("started_by_name", ""),
            }
    return state


def start_machine(room, machine_id, minutes, program, user=None):
    """Start a cycle. Raises MachineBusy if the machine is already running."""
    ends_at = now() + timedelta(minutes=minutes)
    user = user or {}

    if not enabled():
        with _lock:
            current = _memory.get((room, machine_id))
            if current and _is_running(current["ends_at"]):
                raise MachineBusy()
            _memory[(room, machine_id)] = {
                "ends_at": ends_at,
                "program": program,
                "started_by": user.get("apartment", ""),
                "started_by_name": user.get("name", ""),
            }
        return ends_at

    from azure.core import MatchConditions
    from azure.core.exceptions import HttpResponseError, ResourceExistsError, ResourceNotFoundError
    from azure.data.tables import UpdateMode

    table = _table()
    fields = {
        "ends_at": ends_at.isoformat(),
        "program": program,
        "started_at": now().isoformat(),
        "started_by": user.get("apartment", ""),
        "started_by_name": user.get("name", ""),
    }
    try:
        entity = table.get_entity(room, machine_id)
    except ResourceNotFoundError:
        # First use of this machine: create fails if someone created it just before us.
        try:
            table.create_entity({"PartitionKey": room, "RowKey": machine_id, **fields})
            return ends_at
        except ResourceExistsError:
            raise MachineBusy() from None

    previous = datetime.fromisoformat(entity["ends_at"]) if entity.get("ends_at") else None
    if _is_running(previous):
        raise MachineBusy()

    entity.update(fields)
    try:
        # Optimistic concurrency: only write if nobody changed the entity since we read it.
        table.update_entity(
            entity,
            mode=UpdateMode.REPLACE,
            etag=entity.metadata["etag"],
            match_condition=MatchConditions.IfNotModified,
        )
    except HttpResponseError as exc:
        if exc.status_code == 412:
            raise MachineBusy() from None
        raise
    return ends_at


def stop_machine(room, machine_id):
    """Mark a machine as free again (cycle finished early, wrong machine tapped...)."""
    if not enabled():
        with _lock:
            _memory.pop((room, machine_id), None)
        return
    from azure.core.exceptions import ResourceNotFoundError
    from azure.data.tables import UpdateMode

    try:
        _table().update_entity(
            {
                "PartitionKey": room,
                "RowKey": machine_id,
                "ends_at": "",
                "program": "",
                "started_by": "",
            },
            mode=UpdateMode.MERGE,
        )
    except ResourceNotFoundError:
        pass


def reset_memory():
    """Used by the tests."""
    with _lock:
        _memory.clear()
        _memory_cycles.clear()
    _memory_report["data"] = None
