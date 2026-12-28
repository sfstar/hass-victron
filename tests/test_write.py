"""Tests for writes from the victron entities to the device."""

from __future__ import annotations

import asyncio
import time

import pytest

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

ILLEGAL_DATA_VALUE = 3


@pytest.mark.parametrize(
    ("domain", "service", "data", "entity_id", "keeps_state"),
    [
        (
            "number",
            "set_value",
            {"value": 10},
            "number.victron_vebus_activein_currentlimit_227",
            True,
        ),
        (
            "select",
            "select_option",
            {"option": "OFF"},
            "select.victron_vebus_mode_227",
            True,
        ),
        ("switch", "turn_on", {}, "switch.victron_vebus_disablecharge_227", True),
        # A button records the press before it writes, as every button does.
        ("button", "press", {}, "button.victron_vebus_redetectsystem_227", False),
    ],
)
async def test_rejected_write_raises(
    hass: HomeAssistant,
    modbus_server,
    setup_victron,
    domain: str,
    service: str,
    data: dict,
    entity_id: str,
    keeps_state: bool,
) -> None:
    """Report a write the device answers with a Modbus exception as an error."""
    modbus_server.registers[(227, 33)] = 3  # vebus_mode ON
    await setup_victron({"227": ["vebus_registers"]})
    state = hass.states.get(entity_id).state
    modbus_server.write_exception = ILLEGAL_DATA_VALUE

    with pytest.raises(HomeAssistantError, match="rejected the write"):
        await hass.services.async_call(
            domain, service, {ATTR_ENTITY_ID: entity_id, **data}, blocking=True
        )
    await hass.async_block_till_done()

    assert len(modbus_server.writes) == 1
    assert (hass.states.get(entity_id).state == state) is keeps_state


async def test_write_does_not_block_event_loop(
    hass: HomeAssistant, modbus_server, setup_victron
) -> None:
    """Keep the event loop running while the device takes 0.5 s to answer."""
    await setup_victron({"100": ["settings_registers"]})
    modbus_server.write_delay = 0.5
    gaps: list[float] = []
    done = asyncio.Event()

    async def measure() -> None:
        last = time.monotonic()
        while not done.is_set():
            await asyncio.sleep(0.01)
            now = time.monotonic()
            gaps.append(now - last)
            last = now

    task = asyncio.create_task(measure())
    await asyncio.sleep(0.05)
    await hass.services.async_call(
        "number",
        "set_value",
        {
            ATTR_ENTITY_ID: "number.victron_settings_ess_acpowersetpoint_100",
            "value": -100,
        },
        blocking=True,
    )
    done.set()
    await task

    assert modbus_server.writes == [(100, 6, 2700, (65436,))]
    assert max(gaps) < 0.25
