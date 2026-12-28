"""Tests for the victron number platform."""

from __future__ import annotations

import pytest

from homeassistant.components.number import (
    ATTR_VALUE,
    DOMAIN as NUMBER_DOMAIN,
    SERVICE_SET_VALUE,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant


@pytest.mark.parametrize(
    ("unit", "group", "key", "address", "value", "function", "registers"),
    [
        # int16: one register, two's complement
        (
            "100",
            "settings_registers",
            "settings_ess_acpowersetpoint",
            2700,
            -200,
            6,
            (65336,),
        ),
        # int32 and uint32: both registers in one request, high word first
        (
            "227",
            "vebus_registers",
            "vebus_ess_L1_acpowersetpoint",
            96,
            -2500,
            16,
            (65535, 63036),
        ),
        (
            "228",
            "multi_registers",
            "multi_ess_powersetpoint",
            4610,
            1000,
            16,
            (0, 1000),
        ),
        (
            "20",
            "pvinverter_registers",
            "pvinverter_powerlimit",
            1056,
            3000,
            16,
            (0, 3000),
        ),
    ],
)
async def test_set_value_writes_whole_register(
    hass: HomeAssistant,
    modbus_server,
    setup_victron,
    unit: str,
    group: str,
    key: str,
    address: int,
    value: int,
    function: int,
    registers: tuple[int, ...],
) -> None:
    """Write every register of the value's data type, so the device stores it."""
    await setup_victron({unit: [group]})
    entity_id = f"number.victron_{key}_{unit}"

    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: entity_id, ATTR_VALUE: value},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert modbus_server.writes == [(int(unit), function, address, registers)]
    assert float(hass.states.get(entity_id).state) == value
