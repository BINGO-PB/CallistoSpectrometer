# TODO Callisto

## Measurement Modes

```python
measurement_modes = {
    0: "Stop actual mode, go to idle. No data will be stored. Scheduler waits for another entry to be applied to Callisto",
    1: "Spare code",
    2: "Calibration mode. Save measured data to local disc, calibrated in SFU. Storage is compressed as 45*log(S+10). Calibration parameter file needed!",
    3: "Continuous recording or steady mode. Sampled data are stored without calibration on local disc in raw format (digits) 8 bit resolution. This, according to configuration - and frequency - file.",
    4: "Spare code",
    5: "Spare code",
    6: "Spare code",
    7: "Terminate application program, go back to operating system (dangerous, therefore disabled within e-Callisto)",
    8: "Automatic spectral overview OV for periodic radio monitoring (CRAF)",
    9: "Spare code",
}
```

## FPU focus code

```python
antenna_calibration_configs = {
    63: "Left circular polarization, LHCP",
    62: "Right circular polarization, RHCP",
    61: "Spare",
    60: "Spare",
    59: "Linear polarization, dipoles oriented horizontally (most common situation)",
    58: "Linear polarization, dipoles oriented vertically",
    57: "Linear polarization, dipoles oriented north/south",
    56: "Linear polarization, dipoles oriented east/west",
    "55...54": "Linear polarization rotating with hour angle on a polar mount (e.g. Siberia)",
    "53...40": "Spare",
    39: "Hot noise source 20...30 dB ENR",
    38: "Warm noise source 10...20 dB ENR",
    37: "Cold noise source (50 ohm resistor) at ambient temperature",
    "36...30": "Rather cold noise source at temperatures of a Peltier element down to about 200 K",
    "29...20": "Very cold noise source at temperatures of liquid gases (nitrogen, helium etc.) < 77 K",
    "19...10": "Spare",
    "09...00": "Special configurations, e.g. frequency range",
}
```

## Callisto Commands

```python
callisto_commands = {
    "frequency_programming": {
        "F0x": {
            "syntax": "F0x",
            "description": "Set main tuner (0) with frequency x",
            "params": {
                "x": "frequency in MHz"
            }
        },
        "FEadr": {
            "syntax": "FEadr,db1,db2,cb,bb",
            "description": "Store frequency entry in EEPROM",
            "params": {
                "adr": "EEPROM-address or channel number (1…500)",
                "db1": "[(frequency + IF2 + LO) / synthesizer_resolution] / 256",
                "db2": "[(frequency + IF2 + LO) / synthesizer_resolution] % 256",
                "cb": "tuner control byte (see CD1316* datasheet)",
                "bb": "tuner band control byte, 1 of 3 bands (see CD1316* datasheet)",
            },
            "constants": {
                "frequency_range_mhz": (45.0, 870.0),
                "IF2_mhz": 10.7,
                "LO_mhz": {
                    "firmware_lte_1.7": 27.0,
                    "firmware_gte_1.8": 25.43,
                },
                "synthesizer_resolution_khz": 62.5,
            }
        },
        "FRx": {
            "syntax": "FRx",
            "description": "Read frequency number x and code",
            "params": {
                "x": "channel number, 0 <= x < 500"
            },
            "note": "To get a response, set debug mode on <D1>"
        },
        "FLx": {
            "syntax": "FLx",
            "description": "Set low band barrier of the tuner",
            "params": {
                "x": "frequency of the lowest switch barrier (~175 MHz)"
            }
        },
        "FMx": {
            "syntax": "FMx",
            "description": "Set mid band barrier of the tuner",
            "params": {
                "x": "frequency of the middle switch barrier (~450 MHz)"
            }
        },
        "FHx": {
            "syntax": "FHx",
            "description": "Set high band barrier of the tuner",
            "params": {
                "x": "frequency of the highest switch barrier (~870 MHz)"
            }
        },
        "Mx": {
            "syntax": "Mx",
            "description": "Measuring delay",
            "params": {
                "x": "measuring delay in msec or number of m-points per second"
            }
        },
        "GSx": {
            "syntax": "GSx",
            "description": "Set repeat frequency of state machine using internal clock (asynchronous mode)",
            "params": {
                "x": {
                    0: "1.0 Hz",
                    1: "50 Hz",
                    2: "200 Hz",
                    3: "400 Hz",
                    4: "800 Hz",
                }
            },
            "note": "For response, press <?>"
        },
        "GAx": {
            "syntax": "GAx",
            "description": "Set repeat frequency of state machine using external clock (synchronous mode), stored in internal EEPROM",
            "params": {
                "x": {
                    0: "20 Hz",
                    1: "200 Hz",
                    2: "400 Hz",
                }
            },
            "note": "For response, press <?>"
        },
        "Lx": {
            "syntax": "Lx",
            "description": "Sweep length or number of channels",
            "params": {
                "x": "number of channels to be measured in one sweep (1 <= x <= 13120)"
            }
        },
    },

    "measurement": {
        "GD": {
            "syntax": "GD",
            "description": "Stop data transfer of state machine (disable host-client transfer)"
        },
        "GE": {
            "syntax": "GE",
            "description": "Start data transfer of state machine (enable host-client transfer)"
        },
        "Oxxx": {
            "syntax": "Oxxx",
            "description": "Tuner gain — PWM voltage to tuner",
            "params": {
                "xxx": "digits 0...255"
            },
            "note": "To check tuner AGC-voltage, press <U2>"
        },
        "P0": {
            "syntax": "P0",
            "description": "Stop continuous recording at the end of actual sweep"
        },
        "P1": {
            "syntax": "P1",
            "description": "Start continuous recording with beginning of next sweep"
        },
        "P2": {
            "syntax": "P2",
            "description": "Process single sweep real data from F1 to F2"
        },
        "+": {
            "syntax": "+",
            "description": "Next step in actual frequency program (+62.5 kHz)"
        },
        "-": {
            "syntax": "-",
            "description": "One step back in actual frequency program (-62.5 kHz)"
        },
        "T0": {
            "syntax": "T0",
            "description": "Trigger via software — host controller starts a single measurement"
        },
        "T1": {
            "syntax": "T1",
            "description": "Trigger via timer — local timer start measurements controlled by quartz crystal (11.0592 MHz)"
        },
        "T2": {
            "syntax": "T2",
            "description": "Trigger extern — controlled by external event (GPS, atomic clock or DCF77, 1 MHz TTL source)"
        },
        "S1": {
            "syntax": "S1",
            "description": "Start measuring process (parallel or alternating mode / state machine)"
        },
        "S0": {
            "syntax": "S0",
            "description": "Stop measuring process (parallel or alternating mode / state machine)"
        },
    },

    "housekeeping": {
        "C0": {
            "syntax": "C0",
            "description": "Charge pump off — low charge for low phase noise, low frequency changing"
        },
        "C1": {
            "syntax": "C1",
            "description": "Charge pump on — high charge in PLL for high frequency changing"
        },
        "U2": {
            "syntax": "U2",
            "description": "Measure AGC voltage — gain control tuner, set voltage by command <Oxxx>"
        },
        "U3": {"syntax": "U3", "description": "Spare"},
        "U4": {
            "syntax": "U4",
            "description": "Measure emitter voltage — test voltage at emitter BF199"
        },
        "U5": {"syntax": "U5", "description": "Spare"},
        "U6": {
            "syntax": "U6",
            "description": "Measure input voltage — 10/37 of input voltage after diode and fuse"
        },
        "U7": {"syntax": "U7", "description": "Spare"},
    },

    "general": {
        "Cxy": {
            "syntax": "Cxy",
            "description": "Clear bit — set any bit to 0 (0V)",
            "params": {
                "x": "Port (A, B, C, D)",
                "y": "Bit (0–7)"
            }
        },
        "D0": {
            "syntax": "D0",
            "description": "Debugging off — don't send any additional info to host controller"
        },
        "D1": {
            "syntax": "D1",
            "description": "Debugging on — send all relevant info to host controller"
        },
        "?": {
            "syntax": "?",
            "description": "Get status — dump all relevant system information back to host controller"
        },
        "Rx": {
            "syntax": "Rx",
            "description": "Read Port x",
            "params": {
                "x": "Port (A, B, C, D)"
            },
            "returns": "0...255"
        },
        "Ax": {
            "syntax": "Ax",
            "description": "Read ADC channel x",
            "params": {
                "x": "ADC channel (0 <= x <= 7)"
            },
            "returns": "10-bit reduced to 8-bit expressed in HEX"
        },
        "Sxy": {
            "syntax": "Sxy",
            "description": "Set bit at Port x, Bit y to 1 (5V)",
            "params": {
                "x": "Port (A, B, C, D)",
                "y": "Bit (0–7)"
            }
        },
        "fsxy": {
            "syntax": "fsxy",
            "description": "Set focus code — switch RF-path (antenna, calibration unit and hybrids)",
            "params": {
                "x": "code high digit",
                "y": "code low digit (00...63 decimal, use lowercase letters)"
            }
        },
        "%0": {"syntax": "%0", "description": "Set data format: Decimal 10 bit"},
        "%1": {"syntax": "%1", "description": "Set data format: Decimal 8 bit"},
        "%2": {"syntax": "%2", "description": "Set data format: Decimal milli Volt"},
        "%3": {"syntax": "%3", "description": "Set data format: HEX 8 bit with carriage return between data elements"},
        "%4": {"syntax": "%4", "description": "Set data format: HEX 8 bit without carriage return (default binary format, no header)"},
        "%5": {"syntax": "%5", "description": "Set data format: Send frequency and decimal 8 bit"},
    },
}
```

## ROADMAP

### Estrutura de Arquivos

- `callisto/`
  - `domain/`
    - `callistoSpectrometermodel.py`
    - `callistoTCPmodel.py`
    - `callistoSerialServerModel.py`
    - `callistoZMQServerModel.py`
    - `callistoDataModel.py
  - `infrastructure`
    - `config/`
      - `load_config.py`
    - `logger/`
    - `writers/`
      - `h5writer.py`
      - `FITswriter.py`
      - `stdoutwriter.py`
    - `servers`/
      - `TCPserver.py`
      - `SerialServer.py`
      - `ZMQserver.py`
    - `resources/`
      - `FPUcodes.json`
      - `CALLISTOmodrd.json`
      - `CALLISTOserialcmds.json`
      - `FITSheader.json`
      - `H5header.json`
      - `logger.json`
  - `application/`
    - `config_loader.py`
    - `TCPcontroller.py`
    - `ZMQcontroller.py`
    - `daemonizer.py`
    - `verify.py
  - `cli.py`
  - `runtime.py
- `config/`
  - `callisto.cfg`
  - `frq0400.cfg`
  - `scheduler.cfg`
- `settings.toml`

### Funcionalidades

- `callisto --verify-config`
  - Testa integridade dos arquivos de configuração, existência dos caminhos, sintaxe e portas associadas.
- `callisto --verify-hw`
  - Inicia serialserver, faz handshake com dispositovo callisto e deteca firmware
