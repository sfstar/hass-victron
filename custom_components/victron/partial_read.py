"""Read a register block around registers the GX does not serve.

A block is fetched with one request that spans its first to its last
register. When the GX does not back one register in that span, the whole
request fails. These helpers find the unbacked registers and read the rest
of the block in contiguous runs. No Home Assistant imports, so the module
can be tested on its own.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)

# read(unit, address, count) -> response with isError() and .registers
Reader = Callable[[int, int, int], Any]


def register_width(info: Any) -> int:
    """Return how many 16-bit registers one entry spans."""
    data_type = info.dataType
    length = getattr(data_type, "length", None)
    if isinstance(length, int) and length > 0:
        return length
    name = str(getattr(data_type, "name", data_type)).lower()
    if "64" in name:
        return 4
    if "32" in name:
        return 2
    return 1


def _safe_read(read: Reader, unit: int, address: int, count: int) -> Any | None:
    """Read once; return None on any error or short answer."""
    try:
        response = read(unit, address, count)
    except Exception:  # any transport fault means "no data"
        _LOGGER.debug(
            "Read failed: unit %s address %s count %s",
            unit,
            address,
            count,
            exc_info=True,
        )
        return None
    if response is None or response.isError():
        return None
    registers = getattr(response, "registers", None)
    if registers is None or len(registers) < count:
        return None
    return response


def find_unbacked(read: Reader, unit: int, registers: OrderedDict) -> set[str]:
    """Probe each entry on its own and return the keys that do not answer."""
    return {
        key
        for key, info in registers.items()
        if _safe_read(read, unit, info.register, register_width(info)) is None
    }


def contiguous_runs(registers: OrderedDict, unbacked: set[str]) -> list[OrderedDict]:
    """Split a block into runs of adjacent entries that skip unbacked keys."""
    runs: list[OrderedDict] = []
    current: OrderedDict = OrderedDict()
    next_address: int | None = None
    for key, info in registers.items():
        if key in unbacked:
            if current:
                runs.append(current)
            current, next_address = OrderedDict(), None
            continue
        if current and info.register != next_address:
            runs.append(current)
            current = OrderedDict()
        current[key] = info
        next_address = info.register + register_width(info)
    if current:
        runs.append(current)
    return runs


def read_runs(
    read: Reader, unit: int, runs: list[OrderedDict]
) -> list[tuple[OrderedDict, Any]] | None:
    """Read every run; return None if any run fails."""
    results: list[tuple[OrderedDict, Any]] = []
    for run in runs:
        first = next(iter(run.values()))
        count = sum(register_width(info) for info in run.values())
        response = _safe_read(read, unit, first.register, count)
        if response is None:
            return None
        results.append((run, response))
    return results
