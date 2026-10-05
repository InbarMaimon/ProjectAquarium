## Glossary

Every acronym and abbreviation appearing in `config.py`, `pcap.py`, `probes.py`,
`tests.py` and `interface.py`.

Expansions marked **†** are conventional or inferred: the PCap04 datasheet uses
the token without ever spelling it out.

### Bus / SPI

| Term | Expansion |
|---|---|
| `SPI` | Serial Peripheral Interface |
| `SIF` | Serial InterFace — datasheet block name for the SPI/I²C unit |
| `IIC` / `I2C` | Inter-Integrated Circuit. `IIC_EN` tied to GND selects SPI |
| `SSN` | Slave Select, N = active-low † |
| `MOSI` / `MISO` | Controller Out Peripheral In / Controller In Peripheral Out |
| `SCK` / `SCL` | Serial ClocK / Serial Clock Line (I²C name on the shared pin) |
| `SDA` | Serial DAta (I²C name on the MOSI pin) |
| `CPOL` / `CPHA` | Clock POLarity / Clock PHAse. Mode 1 = (0, 1) |
| `MSB` | Most Significant Bit first |
| `INTN` | INTerrupt, N = active-low |

### Converter blocks

| Term | Expansion |
|---|---|
| `CDC` | Capacitance-to-Digital Converter |
| `RDC` | Resistance-to-Digital Converter |
| `TDC` | Time-to-Digital Converter — the timing core both front ends feed |
| `DSP` | Digital Signal Processor, on-chip; runs the 548 B firmware image |
| `BG` | BandGap voltage reference. `BG_PERM` = permanently on |
| `DAC` | Digital-to-Analog Converter |
| `ADC` | Analog-to-Digital Converter — RP2350 side only (GP28 tap) |
| `PDM` / `PWM` | Pulse-Density / Pulse-Width Modulation, the output encodings on PI0–PI2 |

### Clocks

| Term | Expansion |
|---|---|
| `OLF` | Oscillator, Low Frequency † — internal, 25–96.4 kHz spread, 61.67 kHz on this part |
| `OHF` | Oscillator, High Frequency † — internal, ~2 MHz |
| `OX` | External Oscillator (quartz). `OX_RUN`, `OX_DIS`, `OX_STOP`, `OX_AUTOSTOP_DIS` |
| `CTUNE` / `FTUNE` | Coarse / Fine TUNE of OLF (CFG0) |

### Ports and pins

| Term | Expansion |
|---|---|
| `PC0`–`PC6` | Port, Capacitance † . PC6 is the internal reference capacitor |
| `PCAUX` | Port, Capacitance AUXiliary — the external discharge-resistor node |
| `PG0`–`PG5` | General-purpose I/O ports |
| `PI0`–`PI2` | Pulse Interface † outputs, i.e. the PDM/PWM pins |
| `GP0`–`GP28` | RP2350 General-Purpose I/O |
| `VDD` / `GND` | Supply / ground |
| `R4` | Reference designator on the EVA-KIT, not an acronym: the 100 Ω external discharge resistor |

### Config fields

| Term | Expansion |
|---|---|
| `CFG` | ConFiGuration register |
| `C_AVRG` | Capacitance AVeRaGing count (CFG7:8) |
| `C_FAKE` | Number of dummy ("fake") charge cycles discarded before a real one |
| `C_TRIG_SEL` | CDC TRIGger SELect: continuous / timer / pin |
| `CONV_TIME` | CONVersion TIME |
| `RCHG_SEL` | Recharge (charge resistor) SELect — inverted on this part: 0 → 10 kΩ, 1 → 180 kΩ |
| `RDCHG` | Resistor, DisCHarGe. Suffixes `_INT_EN`, `_EXT_EN`, `_EXT_PERM`, `_INT_SEL0/1`, `_OPEN` |
| `C_COMP_INT` / `_EXT` | Capacitance COMPensation: INTernal (on-chip parasitics + comparator delay) / EXTernal (stray) |
| `AUX_CINT` | AUXiliary port active during the C-INTernal reference conversion |
| `AUX_PD_DIS` | AUXiliary Pull-Down DISable |
| `WD` | WatchDog. `WD_DIS` = 0x5A disables it |
| `MEM_CTRL` | MEMory ConTRoL (CFG54) — arms store / recall / erase |
| `QHA` (`TDC_QHA_SEL`) | Not expanded anywhere in the datasheet; ams-internal |
| `MUPU` (`TDC_MUPU_SPEED`, `_NO`) | Not expanded; ams-internal, cognate with `Mup_Err` |

### Status and error flags

| Term | Expansion |
|---|---|
| `POR` | Power-On Reset — both the opcode (0x88) and the reset condition |
| `POR_WDOG` / `POR_CFG` | Reset forced by WatchDoG overflow / by ConFiGuration interference |
| `CDC_DSP_COLL` | COLLision: CDC triggered while the DSP was busy |
| `AUTOBOOT` | Firmware auto-loaded from NVRAM at power-on |
| `OVFL` (`Err_Ovfl`) | OVerFLow |
| `COMB` (`Comb_Err`) | COMBination error |
| `MUP` (`Mup_Err`) | Not expanded. The datasheet defines it only as a TDC error raised while the CDC was busy |
| `RUNBIT` | CFG47 bit 0. Run state, not configuration |

### Memory and lifecycle

| Term | Expansion |
|---|---|
| `RAM` / `SRAM` | Random-Access / Static RAM. Firmware lives in volatile SRAM here |
| `NVRAM` | Non-Volatile RAM (blank on this board) |
| `NV_RECALL`, `nv_store`, `nv_erase` | Non-Volatile opcodes |
| `FW` | FirmWare |
| `INIT` | Reinitializes front end + DSP. An opcode name, not an acronym |

### Software and host

| Term | Expansion |
|---|---|
| `FPP` | Fixed-Point Position † — 27, so results are unsigned 5i.27f |
| `CREF_PF` | C-REFerence in PicoFarads |
| `u32_le` | unsigned 32-bit, Little-Endian |
| `IRQ` | Interrupt ReQuest |
| `REPL` | Read-Eval-Print Loop |
| `RP2350` | Raspberry Pi silicon part number (Pico 2 W) |
| `EVA-KIT` | EVAluation kit |
| `RC` | Resistor–Capacitor (time constant) |
| `ams` / `AMS` | ams AG, now ams-OSRAM; original vendor, line now held by ScioSense. In `config.py` comments, "AMS mandatory" means a vendor-mandated register value |

## Comments
- RDCHG_EXT_PERM = Register 3 bit 1: Connects port PCAUX permanently, i.e. throughout the detection cycle, which apparently forms a voltage divider that kills most of the voltage on the sensors.