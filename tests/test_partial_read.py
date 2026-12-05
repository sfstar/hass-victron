"""Tests for partial_read. Loaded by path so Home Assistant is not needed."""

from collections import OrderedDict
from dataclasses import dataclass
import importlib.util
from pathlib import Path

_PATH = (
    Path(__file__).parent.parent / "custom_components" / "victron" / "partial_read.py"
)
_SPEC = importlib.util.spec_from_file_location("partial_read", _PATH)
partial_read = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(partial_read)


@dataclass
class Info:
    """Stand-in for const.RegisterInfo."""

    register: int
    dataType: object = "uint16"  # noqa: N815 - mirrors RegisterInfo


@dataclass
class Text:
    """Stand-in for const.STRING."""

    length: int


class Response:
    """Stand-in for a pymodbus response."""

    def __init__(self, registers=None) -> None:
        """Hold the registers, or None for an exception response."""
        self.registers = registers

    def isError(self) -> bool:
        """Return True for an exception response."""
        return self.registers is None


def device(unbacked: set[int]):
    """Return a reader that fails any request touching an unbacked address."""

    def read(unit, address, count):
        span = range(address, address + count)
        if any(a in unbacked for a in span):
            return Response()
        return Response(list(span))

    return read


def block() -> OrderedDict:
    """Return a block shaped like settings_registers (2700-2712)."""
    return OrderedDict((f"r{a}", Info(a)) for a in range(2700, 2713))


def values(results) -> dict:
    """Map each key to the first register value read for it."""
    out = {}
    for run, response in results:
        offset = 0
        for key, info in run.items():
            out[key] = response.registers[offset]
            offset += partial_read.register_width(info)
    return out


def test_register_width() -> None:
    """Widths follow the data type."""
    assert partial_read.register_width(Info(1, "int16")) == 1
    assert partial_read.register_width(Info(1, "uint32")) == 2
    assert partial_read.register_width(Info(1, "int64")) == 4
    assert partial_read.register_width(Info(1, Text(7))) == 7


def test_reads_around_unbacked_registers() -> None:
    """One bad register in the middle and two at the end cost only those."""
    read = device({2709, 2711, 2712})
    unbacked = partial_read.find_unbacked(read, 100, block())
    assert unbacked == {"r2709", "r2711", "r2712"}
    runs = partial_read.contiguous_runs(block(), unbacked)
    assert [list(run) for run in runs] == [
        [f"r{a}" for a in range(2700, 2709)],
        ["r2710"],
    ]
    got = values(partial_read.read_runs(read, 100, runs))
    assert got == {f"r{a}": a for a in range(2700, 2711) if a != 2709}


def test_wide_registers_keep_their_offsets() -> None:
    """A 32-bit entry advances the offset by two."""
    regs = OrderedDict(
        a=Info(10), b=Info(11, "uint32"), c=Info(13), d=Info(14), e=Info(15)
    )
    read = device({14})
    unbacked = partial_read.find_unbacked(read, 1, regs)
    assert unbacked == {"d"}
    got = values(
        partial_read.read_runs(read, 1, partial_read.contiguous_runs(regs, unbacked))
    )
    assert got == {"a": 10, "b": 11, "c": 13, "e": 15}


def test_gap_in_addresses_starts_a_new_run() -> None:
    """Entries that are not adjacent are never read as one run."""
    regs = OrderedDict(a=Info(10), b=Info(11), c=Info(20))
    runs = partial_read.contiguous_runs(regs, set())
    assert [list(run) for run in runs] == [["a", "b"], ["c"]]


def test_absent_device_has_no_runs() -> None:
    """When nothing answers, every key is unbacked."""
    read = device(set(range(5000)))
    unbacked = partial_read.find_unbacked(read, 100, block())
    assert unbacked == set(block())
    assert partial_read.contiguous_runs(block(), unbacked) == []


def test_failed_run_returns_none() -> None:
    """A run that fails later is reported, not half-parsed."""
    runs = partial_read.contiguous_runs(block(), {"r2709"})
    assert partial_read.read_runs(device({2700}), 100, runs) is None


def test_reader_exception_counts_as_no_data() -> None:
    """A transport fault is treated like an error response."""

    def read(unit, address, count):
        raise OSError("down")

    assert partial_read.find_unbacked(read, 100, block()) == set(block())
