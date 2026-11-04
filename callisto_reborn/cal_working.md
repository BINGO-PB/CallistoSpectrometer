RY1 - Relay - Switches antenna A1, A2
RY2 - Relay - 
RY3 - Relay
RY4 - Relay

| RY1 | RY2 | RY3 | RY4 | Function |
|-----|-----|-----|-----|----------|
| 0 | 0 | -- | -- | Sky |
| 1 | 0 | -- | -- | Antenna A2 - Cold |
|--|1 | 1 | 0 | Hot |
|--|1 | 0 | 1 | Warm |
|--|1 | 1 |

Command to control calibration unit Effect
V? Sends current software version to the host
RESET Execute a soft-reset on Arduino
U28 Measures supply voltage of noise source + relays
tcu Measures and shows temperature of cold plate
UR Measures return contact voltage of RF-relays
debug0 Switches off debug information
debug1 Activates printing of debug information
echo0 Switches off command echo
echo1 Activates echoing of commands
Tcold Switches calibration unit to A2 (reference)
Tsky Switches calibration unit to A1 (antenna)
Twarm Switches calibration to noise source +5 dB ENR
Thot Switches calibration to noise source +15 dB ENR
TestX Switches all RF-relays into position J1
TestY Switches all RF-relays into position J2
Pheat Switches Peltier system into heating
Pcool Switches Peltier system into cooling
Poff Switches Peltier power off
con1 Temperature control automatic on
con0 Temperature control automatic off
Tnom%f Set nominal temperature, e.g. Tnom300 [K]
Ttol%f Set tolerance (+/-) for temperature control [K]
Rest Illegal command -> error message

Commanding the calibration unit can be checked with PUTTY.EXE or HyperTermainal.exe. Communication
parameter are: 9600,8N1 no handshake and local echo. Commands need to be entered with ENTER key at
the end of the command.