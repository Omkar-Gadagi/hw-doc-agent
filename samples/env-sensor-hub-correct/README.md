# Environmental Sensor Hub (ESH-410)

Collects temperature and humidity from an on-board sensor and an external I2C probe,
and serves them over Ethernet (Modbus TCP) and RS485 (Modbus RTU).

## Key specs

- **Input voltage:** 10-30 VDC
- **IP rating:** IP54
- **Firmware version:** 2.1.0

## Interfaces

| Interface | Details |
|---|---|
| Ethernet | 10/100 Mbit/s, RJ45 |
| RS485 | Modbus RTU |
| Sensor port | I2C probe, JST-PH 4-pin |
| USB | USB-C service port |

## Network

DHCP is on by default. If no DHCP server answers within 30 s, the unit uses the
fallback address 192.168.1.100 (subnet 255.255.255.0).

## Modbus registers (input registers, function 04)

- 30001: on-board temperature, signed, 0.01 degC per bit
- 30002: on-board relative humidity, 0.01 %RH per bit
- 30003: probe temperature, signed, 0.01 degC per bit
- 30004: probe relative humidity, 0.01 %RH per bit
- 30005: status bits (bit 0 = probe present, bit 1 = sensor fault)

The same registers are served over Modbus TCP (port 502) and Modbus RTU
(address 10, 19200 baud, 8 data bits, even parity, 1 stop bit).

## Firmware update

Hold BOOT while applying power, connect the USB-C service port to a PC and run
the update tool. Release BOOT once the PC detects the bootloader.
