"""Tests for setting up the victron integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant


async def test_unload_closes_connection(
    hass: HomeAssistant, modbus_server, setup_victron
) -> None:
    """Close the Modbus connection when the entry unloads, as on every reload."""
    entry = await setup_victron({"100": ["system_battery_registers"]})
    await modbus_server.wait_for_connections(1)

    assert await hass.config_entries.async_unload(entry.entry_id)

    assert entry.state is ConfigEntryState.NOT_LOADED
    await modbus_server.wait_for_connections(0)
