"""Size estimates for overlapping cleanup rules, without retaining file lists in the UI."""
from __future__ import annotations

import ctypes
import os
import struct
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from time import monotonic

from . import cleaner_core as core


@dataclass
class Estimates:
    sizes: dict = field(default_factory=dict)
    errors: dict = field(default_factory=dict)
    # Each bucket counts bytes matched by exactly this combination of rules.
    buckets: dict = field(default_factory=dict)


def group_rules(rules):
    """Group parent/child and identical roots regardless of input order."""
    roots = defaultdict(dict)
    for key, rule in rules.items():
        roots[core.canonical(rule[1])][key] = rule
    groups = defaultdict(dict)
    for path, entries in roots.items():
        root = parent = path
        while parent != os.path.dirname(parent):
            parent = os.path.dirname(parent)
            if parent in roots:
                root = parent
        groups[root].update(entries)
    return groups


def estimate_group(rules, stop, conditions, policy, protected):
    result = Estimates()
    # Duplicate targets with identical conditions can reuse the entire result.
    jobs = defaultdict(dict)
    for key, rule in rules.items():
        cond = core.validate_conditions(conditions.get(core.rule_id(rule), {}))
        identity = (core.canonical(rule[1]), rule[2], rule[6].lower(), tuple(cond.values()))
        jobs[identity][key] = rule

    cache = {} if len(jobs) > 1 else None
    matches = {}
    owners = []
    for entries in jobs.values():
        if stop.is_set():
            return None
        rule = next(iter(entries.values()))
        enabled = (*rule[:3], True, *rule[4:])
        scan = core.CandidateScan([enabled], stop, protected, condition_overrides=conditions,
                                  policy=policy, estimate_only=True)
        scan.cache = cache
        mask = 1 << len(owners)
        owners.append(entries)
        total = 0
        for path, size in scan:
            total += size
            if cache is not None and size:
                previous, _ = matches.get(path, (0, 0))
                matches[path] = (previous | mask, size)
        if stop.is_set():
            return None
        result.sizes.update(dict.fromkeys(entries, total))
        if scan.plan["errors"]:
            result.errors.update(dict.fromkeys(entries, scan.plan["errors"][0]))
        if cache is None:
            result.buckets[frozenset(entries)] = total

    by_mask = defaultdict(int)
    for mask, size in matches.values():
        by_mask[mask] += size
    for mask, size in by_mask.items():
        keys = frozenset(key for i, entries in enumerate(owners) if mask & (1 << i) for key in entries)
        result.buckets[keys] = size
    return result


def storage_type(drive):
    """Read the seek-penalty flag without spawning PowerShell on a cold start."""
    if os.name != "nt":
        return "Unknown"
    import win32file
    import pywintypes
    try:
        volume = win32file.CreateFile("\\\\.\\" + drive, 0, 3, None, win32file.OPEN_EXISTING, 0, None)
        try:
            # IOCTL_STORAGE_QUERY_PROPERTY / StorageDeviceSeekPenaltyProperty
            query = struct.pack("<III", 7, 0, 0)
            data = win32file.DeviceIoControl(volume, 0x002D1400, query, 12)
            if len(data) >= 9:
                return "HDD" if data[8] else "SSD"
        finally:
            volume.Close()
    except pywintypes.error:
        pass
    return "Unknown"


def _cpu_times():
    idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
    if os.name == "nt" and ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return idle.value, kernel.value + user.value
    return 0, 0


def scan_groups(groups, stop, protected, drive_limits):
    """Bound outstanding work by storage type and back off under CPU pressure."""
    store = core.current_store()
    conditions = store.get("conditions", {}) if store else {}
    policy = core.Policy()
    queues = defaultdict(list)
    for root, rules in groups.items():
        queues[os.path.splitdrive(root)[0].upper()].append(rules)
    busy = defaultdict(int)
    pending = {}
    limit = min(8, os.cpu_count() or 4, len(groups))
    if not limit:
        return
    capacity = limit
    sample_time = monotonic()
    idle, total = _cpu_times()
    with ThreadPoolExecutor(max_workers=limit, thread_name_prefix="estimate") as pool:
        while not stop.is_set():
            if monotonic() - sample_time > .25:
                new_idle, new_total = _cpu_times()
                if new_total > total:
                    idle_fraction = (new_idle - idle) / (new_total - total)
                    capacity = max(1, limit // 2) if idle_fraction < .15 else limit
                idle, total, sample_time = new_idle, new_total, monotonic()
            for drive, queue in queues.items():
                while queue and busy[drive] < drive_limits.get(drive, 4) and len(pending) < capacity:
                    rules = queue.pop()
                    future = pool.submit(estimate_group, rules, stop, conditions, policy, protected)
                    pending[future] = (drive, rules)
                    busy[drive] += 1
            if not pending:
                break
            ready, _ = wait(pending, timeout=.1, return_when=FIRST_COMPLETED)
            for future in ready:
                drive, rules = pending.pop(future)
                busy[drive] -= 1
                try:
                    result = future.result()
                except Exception as exc:
                    result = Estimates(errors=dict.fromkeys(rules, str(exc)))
                if result is not None and not stop.is_set():
                    yield result
