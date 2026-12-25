"""Support for victron energy slider number entities."""

from __future__ import annotations

from dataclasses import dataclass
import logging

from homeassistant import config_entries
from homeassistant.components.number import (
    DOMAIN as NUMBER_DOMAIN,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import (
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .base import VictronWriteBaseEntityDescription
from .const import (
    CONF_AC_CURRENT_LIMIT,
    CONF_AC_SYSTEM_VOLTAGE,
    CONF_ADVANCED_OPTIONS,
    CONF_DC_CURRENT_LIMIT,
    CONF_DC_SYSTEM_VOLTAGE,
    CONF_NUMBER_OF_PHASES,
    CONF_USE_SLIDERS,
    DOMAIN,
    INT16,
    INT32,
    UINT16,
    UINT16_MAX,
    UINT32,
    SliderWriteType,
    register_info_dict,
)
from .coordinator import victronEnergyDeviceUpdateCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: config_entries.ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up victron switch devices."""
    victron_coordinator: victronEnergyDeviceUpdateCoordinator = hass.data[DOMAIN][
        config_entry.entry_id
    ]
    _LOGGER.debug("attempting to setup number entities")
    descriptions = []
    _LOGGER.debug(config_entry)
    # TODO cleanup
    if config_entry.options[CONF_ADVANCED_OPTIONS]:
        register_set = victron_coordinator.processed_data()["register_set"]
        for slave, registerLedger in register_set.items():
            for name in registerLedger:
                for register_name, registerInfo in register_info_dict[name].items():
                    _LOGGER.debug(
                        "unit == %s registerLedger == %s registerInfo",
                        slave,
                        registerLedger,
                    )

                    if isinstance(registerInfo.entityType, SliderWriteType):
                        min_value, max_value = clamp_to_register(
                            determine_min_value(
                                registerInfo.unit,
                                config_entry.options,
                                registerInfo.entityType.powerType,
                                registerInfo.entityType.negative,
                            ),
                            determine_max_value(
                                registerInfo.unit,
                                config_entry.options,
                                registerInfo.entityType.powerType,
                            ),
                            registerInfo.dataType,
                            registerInfo.scale,
                        )
                        description = VictronEntityDescription(
                            key=register_name,
                            name=register_name.replace("_", " "),
                            slave=slave,
                            native_unit_of_measurement=(registerInfo.unit if isinstance(registerInfo.unit, str) else None),
                            mode=NumberMode.SLIDER
                            if config_entry.options[CONF_USE_SLIDERS]
                            else NumberMode.BOX,
                            native_min_value=min_value,
                            native_max_value=max_value,
                            entity_category=EntityCategory.CONFIG,
                            address=registerInfo.register,
                            scale=registerInfo.scale,
                            native_step=registerInfo.step,
                            data_type=registerInfo.dataType,
                        )
                        _LOGGER.debug("composed description == %s", descriptions)
                        descriptions.append(description)

    entities = []
    entity = {}
    for description in descriptions:
        entity = description
        try:
            entities.append(VictronNumber(victron_coordinator, entity))
        except KeyError:
            # A unit present in the stored register set returned no data for this
            # register -- e.g. the device is powered off, physically absent, or
            # simply does not implement it. Skip just this entity.
            #
            # Previously the KeyError propagated out of async_setup_entry, so a
            # single dead unit removed EVERY number entity across ALL units. That
            # silently disables unrelated controls (e.g. an unpowered battery
            # monitor taking out the inverter's AC input current limit), with no
            # user-visible error. See issue #450.
            _LOGGER.warning(
                "Skipping number entity '%s' for unit %s: the unit returned no data "
                "for this register. Other entities are unaffected",
                description.key,
                description.slave,
            )
    _LOGGER.debug("adding number")
    async_add_entities(entities)
    _LOGGER.debug("adding numbering")


def determine_min_value(
    unit, config_entry: config_entries.ConfigEntry, powerType, negative: bool
) -> int:
    """Determine the minimum value for a number entity."""
    if unit == PERCENTAGE:
        return 0
    if unit == UnitOfElectricPotential.VOLT:
        series_type = (
            int(config_entry[CONF_DC_SYSTEM_VOLTAGE]) / 3
        )  # statically based on lifepo4 cells
        return series_type * 2.5  # statically based on lifepo4 cells
    if unit == UnitOfPower.WATT:
        if negative:
            min_value = (
                (
                    int(config_entry[CONF_AC_SYSTEM_VOLTAGE])
                    * int(config_entry[CONF_NUMBER_OF_PHASES])
                    * config_entry[CONF_AC_CURRENT_LIMIT]
                )
                if powerType == "AC"
                else (
                    int(config_entry[CONF_DC_SYSTEM_VOLTAGE])
                    * config_entry[CONF_DC_CURRENT_LIMIT]
                )
            )
            rounded_min = -round(min_value / 100) * 100
            _LOGGER.debug(rounded_min)
            return rounded_min
        return 0
    if unit == UnitOfElectricCurrent.AMPERE:
        if negative:
            if powerType == "AC":
                return -config_entry[CONF_AC_CURRENT_LIMIT]
            if powerType == "DC":
                return -config_entry[CONF_DC_CURRENT_LIMIT]
            return None
        return 0
    return 0


def determine_max_value(
    unit, config_entry: config_entries.ConfigEntry, powerType
) -> int:
    """Determine the maximum value for a number entity."""
    if unit == PERCENTAGE:
        return 100
    if unit == UnitOfElectricPotential.VOLT:
        series_type = (
            int(config_entry[CONF_DC_SYSTEM_VOLTAGE]) / 3
        )  # statically based on lifepo4 cells
        return series_type * 3.65  # statically based on lifepo4 cells
    if unit == UnitOfPower.WATT:
        max_value = (
            (
                int(config_entry[CONF_AC_SYSTEM_VOLTAGE])
                * int(config_entry[CONF_NUMBER_OF_PHASES])
                * config_entry[CONF_AC_CURRENT_LIMIT]
            )
            if powerType == "AC"
            else (
                int(config_entry[CONF_DC_SYSTEM_VOLTAGE])
                * config_entry[CONF_DC_CURRENT_LIMIT]
            )
        )
        return round(max_value / 100) * 100
    if unit == UnitOfElectricCurrent.AMPERE:
        if powerType == "AC":
            return config_entry[CONF_AC_CURRENT_LIMIT]
        if powerType == "DC":
            return config_entry[CONF_DC_CURRENT_LIMIT]
        return None
    if powerType == "uint16":
        return UINT16_MAX
    return 0


REGISTER_RANGES = {
    INT16: (-(2**15), 2**15 - 1),
    UINT16: (0, 2**16 - 1),
    INT32: (-(2**31), 2**31 - 1),
    UINT32: (0, 2**32 - 1),
}


def clamp_to_register(min_value, max_value, data_type, scale):
    """Limit the range to the values the register can hold.

    The range from the options can exceed the register: 3 phases of 230 V and
    80 A give -55200 W, but an int16 register at scale 1 holds -32768 to 32767,
    and a larger value wraps around and changes its sign.
    """
    if data_type not in REGISTER_RANGES:
        return min_value, max_value
    low, high = (raw / (scale or 1) for raw in REGISTER_RANGES[data_type])
    if min_value is not None:
        min_value = max(min_value, low)
    if max_value is not None:
        max_value = min(max_value, high)
    return min_value, max_value


@dataclass
class VictronNumberMixin:
    """A class that describes number entities."""

    scale: int | None = None
    mode: bool | None = None
    data_type: str = UINT16


@dataclass
class VictronNumberStep:
    """A class that adds stepping to number entities."""

    native_step: float = 0


@dataclass
class VictronEntityDescription(
    NumberEntityDescription,
    VictronWriteBaseEntityDescription,
    VictronNumberMixin,
    VictronNumberStep,
):
    """Describes victron number entity."""

    # Overwrite base entitydescription property to resolve automatic property ordering issues when a mix of non-default and default properties are used
    key: str | None = None


class VictronNumber(NumberEntity):
    """Victron number."""

    description: VictronEntityDescription

    def __init__(
        self,
        coordinator: victronEnergyDeviceUpdateCoordinator,
        description: VictronEntityDescription,
    ) -> None:
        """Initialize the entity."""
        self.coordinator = coordinator
        self.description = description
        self._attr_name = f"{description.name}"

        self.data_key = str(self.description.slave) + "." + str(self.description.key)

        self._attr_native_value = self.description.value_fn(
            self.coordinator.processed_data(),
            self.description.slave,
            self.description.key,
        )

        self._attr_unique_id = f"{self.description.slave}_{self.description.key}"
        if self.description.slave not in (100, 225):
            self.entity_id = f"{NUMBER_DOMAIN}.{DOMAIN}_{self.description.key}_{self.description.slave}".lower()
        else:
            self.entity_id = f"{NUMBER_DOMAIN}.{DOMAIN}_{self.description.key}".lower()

        self._attr_mode = self.description.mode

    async def async_set_native_value(self, value: float) -> None:
        """Update the current value."""
        # TODO convert float to int again with scale respected
        raw = self.coordinator.encode_scaling(
            value,
            self.description.native_unit_of_measurement,
            self.description.scale,
        )
        if self.description.data_type in (INT32, UINT32):
            # Both registers in one request, high word first. The GX merges a
            # write of one register into the current value of the other.
            raw &= 0xFFFFFFFF
            await self.coordinator.async_write_registers(
                unit=self.description.slave,
                address=self.description.address,
                values=[raw >> 16, raw & UINT16_MAX],
            )
        else:
            if raw < 0:
                raw += UINT16_MAX + 1
            await self.coordinator.async_write_register(
                unit=self.description.slave,
                address=self.description.address,
                value=raw,
            )
        await self.coordinator.async_update_local_entry(self.data_key, int(value))

    @property
    def native_value(self) -> float | None:
        """Return the state of the entity."""
        try:
            value = self.description.value_fn(
                data=self.coordinator.processed_data(),
                slave=self.description.slave,
                key=self.description.key,
            )
        except KeyError:
            # The unit stopped returning this register after setup (device powered
            # off or went offline). Report unknown rather than raising on every
            # coordinator update.
            return None
        return value

    @property
    def native_step(self) -> float | None:
        """Return the step width of the entity."""
        if (
            self.description.mode != NumberMode.SLIDER
        ):  # allow users to skip stepping in case of box mode
            return None
        if self.description.native_step > 0:
            return self.description.native_step
        _max = self.native_max_value
        _min = self.native_min_value
        gap = len(list(range(int(_min), int(_max), 1)))
        # TODO optimize gap step selection
        if gap >= 3000:
            return 100
        if 3000 > gap > 100:
            return 10
        return 1

    @property
    def native_min_value(self) -> float:
        """Return the minimum value of the entity."""
        return self.description.native_min_value

    @property
    def native_max_value(self) -> float:
        """Return the maximum value of the entity."""
        return self.description.native_max_value

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        full_key = str(self.description.slave) + "." + self.description.key
        return self.coordinator.processed_data()["availability"][full_key]

    @property
    def device_info(self) -> entity.DeviceInfo:
        """Return the device info."""
        return entity.DeviceInfo(
            identifiers={(DOMAIN, self.unique_id.split("_")[0])},
            name=self.unique_id.split("_")[1],
            model=self.unique_id.split("_")[0],
            manufacturer="victron",
        )
