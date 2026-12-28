"""Fixtures for the victron tests.

ModbusServer stands in for the GX device. It answers read holding registers
(3), write single register (6) and write multiple registers (16), and reads
registers that were never written as 0. It runs on its own event loop in a
thread, because the integration uses the blocking pymodbus client.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Generator
import struct
import threading

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.victron.const import (
    CONF_AC_CURRENT_LIMIT,
    CONF_AC_SYSTEM_VOLTAGE,
    CONF_ADVANCED_OPTIONS,
    CONF_DC_CURRENT_LIMIT,
    CONF_DC_SYSTEM_VOLTAGE,
    CONF_HOST,
    CONF_INTERVAL,
    CONF_NUMBER_OF_PHASES,
    CONF_PORT,
    CONF_USE_SLIDERS,
    DOMAIN,
    SCAN_REGISTERS,
)
from homeassistant.core import HomeAssistant


class ModbusServer:
    """Modbus TCP server that keeps registers per unit and records writes."""

    def __init__(self) -> None:
        """Initialize an empty register map."""
        self.registers: dict[tuple[int, int], int] = {}
        self.writes: list[tuple[int, int, int, tuple[int, ...]]] = []
        self.write_delay = 0.0
        self.write_exception: int | None = None
        self.open_connections = 0
        self.port = 0
        self._loop = asyncio.new_event_loop()
        self._server: asyncio.Server | None = None
        self._thread = threading.Thread(
            target=self._loop.run_forever, name="modbus_server", daemon=True
        )

    def start(self) -> None:
        """Start listening on a free port on 127.0.0.1."""
        self._thread.start()
        self._server = asyncio.run_coroutine_threadsafe(
            asyncio.start_server(self._handle, "127.0.0.1", 0), self._loop
        ).result()
        self.port = self._server.sockets[0].getsockname()[1]

    def stop(self) -> None:
        """Close the server and every open connection, then end the thread."""

        async def close() -> None:
            self._server.close()
            self._server.close_clients()
            await self._server.wait_closed()

        asyncio.run_coroutine_threadsafe(close(), self._loop).result()
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join()
        self._loop.close()

    async def wait_for_connections(self, count: int, timeout: float = 2) -> None:
        """Wait until the server has count open connections, or fail."""
        async with asyncio.timeout(timeout):
            while self.open_connections != count:
                await asyncio.sleep(0.01)

    def value(self, unit: int, address: int, count: int = 1) -> list[int]:
        """Return the raw register values stored for a unit."""
        return [self.registers.get((unit, address + i), 0) for i in range(count)]

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.open_connections += 1
        try:
            while True:
                header = await reader.readexactly(7)
                transaction, _, length, unit = struct.unpack(">HHHB", header)
                pdu = await reader.readexactly(length - 1)
                reply = await self._reply(unit, pdu)
                writer.write(
                    struct.pack(">HHHB", transaction, 0, len(reply) + 1, unit) + reply
                )
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.open_connections -= 1
            writer.close()

    async def _reply(self, unit: int, pdu: bytes) -> bytes:
        function = pdu[0]
        if function == 3:
            address, count = struct.unpack(">HH", pdu[1:5])
            values = self.value(unit, address, count)
            return bytes([3, 2 * count]) + struct.pack(f">{count}H", *values)
        if function in (6, 16):
            if function == 6:
                address, value = struct.unpack(">HH", pdu[1:5])
                values: tuple[int, ...] = (value,)
            else:
                address, count, size = struct.unpack(">HHB", pdu[1:6])
                values = struct.unpack(f">{count}H", pdu[6 : 6 + size])
            self.writes.append((unit, function, address, values))
            if self.write_delay:
                await asyncio.sleep(self.write_delay)
            if self.write_exception is not None:
                return bytes([function | 0x80, self.write_exception])
            for offset, value in enumerate(values):
                self.registers[(unit, address + offset)] = value
            return pdu[:5]
        return bytes([function | 0x80, 1])


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components in every test."""


@pytest.fixture
def modbus_server(socket_enabled: None) -> Generator[ModbusServer]:
    """Run a Modbus TCP server that stands in for the GX device."""
    server = ModbusServer()
    server.start()
    yield server
    server.stop()


@pytest.fixture
def setup_victron(
    hass: HomeAssistant, modbus_server: ModbusServer
) -> Callable[[dict[str, list[str]]], Awaitable[MockConfigEntry]]:
    """Return a function that sets up a write-enabled entry against the server.

    It takes the register groups per unit, as the config flow stores them. The
    entry describes a single-phase 230 V, 45 A system with a 48 V, 100 A battery.
    """

    async def setup(registers: dict[str, list[str]]) -> MockConfigEntry:
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={SCAN_REGISTERS: registers},
            options={
                CONF_HOST: "127.0.0.1",
                CONF_PORT: modbus_server.port,
                CONF_INTERVAL: 3600,
                CONF_ADVANCED_OPTIONS: True,
                CONF_USE_SLIDERS: False,
                CONF_NUMBER_OF_PHASES: 1,
                CONF_AC_SYSTEM_VOLTAGE: 230,
                CONF_AC_CURRENT_LIMIT: 45,
                CONF_DC_SYSTEM_VOLTAGE: 48,
                CONF_DC_CURRENT_LIMIT: 100,
            },
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        return entry

    return setup
