"""Tests for the range of victron number entities."""

from __future__ import annotations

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
from homeassistant.components.number import (
    ATTR_MAX,
    ATTR_MIN,
    ATTR_VALUE,
    DOMAIN as NUMBER_DOMAIN,
    SERVICE_SET_VALUE,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError


async def setup_three_phase(hass: HomeAssistant, port: int) -> None:
    """Set up the settings registers of a 3 x 230 V, 80 A system (55200 W)."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={SCAN_REGISTERS: {"100": ["settings_registers"]}},
        options={
            CONF_HOST: "127.0.0.1",
            CONF_PORT: port,
            CONF_INTERVAL: 3600,
            CONF_ADVANCED_OPTIONS: True,
            CONF_USE_SLIDERS: False,
            CONF_NUMBER_OF_PHASES: 3,
            CONF_AC_SYSTEM_VOLTAGE: 230,
            CONF_AC_CURRENT_LIMIT: 80,
            CONF_DC_SYSTEM_VOLTAGE: 48,
            CONF_DC_CURRENT_LIMIT: 100,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("key", "minimum", "maximum"),
    [
        # register 2700, int16, scale 1: the register limits the range
        ("settings_ess_acpowersetpoint", -32768, 32767),
        # register 2703, int16, scale 0.01: the options limit the range
        ("settings_ess_acpowersetpoint2", -55200, 55200),
    ],
)
async def test_range_fits_register(
    hass: HomeAssistant, modbus_server, key: str, minimum: int, maximum: int
) -> None:
    """Offer only values that the register can hold."""
    await setup_three_phase(hass, modbus_server.port)

    state = hass.states.get(f"number.victron_{key}_100")
    assert state.attributes[ATTR_MIN] == minimum
    assert state.attributes[ATTR_MAX] == maximum


async def test_value_outside_register_is_refused(
    hass: HomeAssistant, modbus_server
) -> None:
    """Refuse -35000 W for an int16 register instead of writing +30536 W."""
    await setup_three_phase(hass, modbus_server.port)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            NUMBER_DOMAIN,
            SERVICE_SET_VALUE,
            {
                ATTR_ENTITY_ID: "number.victron_settings_ess_acpowersetpoint_100",
                ATTR_VALUE: -35000,
            },
            blocking=True,
        )

    assert modbus_server.writes == []
