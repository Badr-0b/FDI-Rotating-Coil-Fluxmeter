# FDI Rotating-Coil Fluxmeter

<p align="center">
  <img src="Assets/renders/hero.png" alt="Render of the FDI rotating-coil fluxmeter boards on a workbench" width="600">
</p>

A four-layer mixed-signal board that reads a rotating search coil and measures the field harmonics of a small permanent-magnet quadrupole. It digitizes the coil voltage with a 32-bit delta-sigma ADC, timestamps every sample and every encoder edge on one timer, and streams the raw data to a PC over USB.

The name comes from the Fast Digital Integrator (FDI), the integrator developed at CERN for rotating-coil measurements of accelerator magnets. This board brings the same method, integrating the coil voltage and tying every sample to shaft angle, onto a single compact board built from off-the-shelf parts.

## How it works

<p align="center">
  <img src="Diagrams/fluxmeter_circuit_overview.png" alt="Block diagram of the fluxmeter board" width="900">
</p>

A stepper motor turns two coils inside a quadrupole made of four N50 magnet blocks. As the coils turn, the flux through them changes and each coil produces a few millivolts.

The coil signals enter through a protection and filter stage: 499 Ω 0.1 % series resistors, BAV199 low-leakage clamps to the ±2.5 V rails, and differential and common-mode RC filters. The ADS1263 then samples both coils. With the sinc1 filter each sample is a gapless average over its conversion period, so the sum of the samples is the integral of the coil voltage, which is the change in flux.

The STM32H562 captures every ADC data-ready pulse and every A, B and index edge of the AS5047P encoder (4096 A/B edges per turn) on one 32-bit timer. The ADC clock comes from the MCU's MCO output, and both the timer and the MCO run from the same 24 MHz crystal, so the flux samples and the shaft angle share a single time base. The board streams the raw samples and timestamps over USB full speed. The PC splits the integral at each encoder edge, runs an FFT over angle and converts the result into field harmonics.

A TMP117 probe logs the magnet temperature, since NdFeB remanence drifts with heat. An ISO7741 isolator drives the stepper driver and keeps motor current out of the ADC ground.

## Boards

The PCB file holds three outlines that share the same 4-layer stackup.

| Board | Size | Contents |
|---|---|---|
| Main board | 96.97 x 83.53 mm | Power, coil front end, ADC, MCU, USB, encoder input, isolated motor interface |
| Encoder board | 19.50 x 28.00 mm | AS5047P magnetic encoder (U13), connector J7 |
| Temperature probe | 18.50 x 14.50 mm | TMP117 sensor (U14), connector J8 |

Cables join J4 to J7 (encoder) and J6 to J8 (temperature). Each board has its own fab and assembly package, see [Manufacturing](#manufacturing).

## Main parts

| Ref | Part | Role |
|---|---|---|
| U1 | [TI ADS1263](https://www.ti.com/lit/ds/symlink/ads1263.pdf) | 32-bit delta-sigma ADC with PGA, samples both coils |
| U6 | [ST STM32H562RIT6](https://www.st.com/resource/en/datasheet/stm32h562rg.pdf) | MCU: timestamps, encoder decoding, USB streaming |
| Y1 | [SCTF SX3B24.000F1010F30](https://www.lcsc.com/product-detail/C2901677.html) | 24 MHz crystal, the single time base for the timers and the ADC clock |
| U4 | [TI LM27762](https://www.ti.com/lit/ds/symlink/lm27762.pdf) | Charge pump for the +2.5 V and -2.5 V analog rails |
| U3 | [TI TLV75733P](https://www.ti.com/lit/ds/symlink/tlv757p.pdf) | 3.3 V LDO for the digital side |
| U15 | [TI TPS22917](https://www.ti.com/lit/ds/symlink/tps22917.pdf) | Soft-start load switch after the input fuse |
| U12 | [TI ISO7741](https://www.ti.com/lit/ds/symlink/iso7741.pdf) | Digital isolator for step, direction and UART to the motor driver |
| U13 | [Infineon (formerly ams OSRAM) AS5047P](https://www.infineon.com/assets/row/public/documents/30/49/infineon-as5047p-datasheet-en.pdf) | Magnetic angle encoder on the encoder board |
| U14 | [TI TMP117](https://www.ti.com/lit/ds/symlink/tmp117.pdf) | Magnet temperature sensor on the probe board |
| U9 to U11 | [TI SN74LVC1G17](https://www.ti.com/lit/ds/symlink/sn74lvc1g17.pdf) | Schmitt buffers for the encoder A, B and index lines |
| U2 | [ST USBLC6-2SC6](https://www.st.com/resource/en/datasheet/usblc6-2.pdf) | USB ESD protection |
| U7, U8 | [TI TPD4E05U06](https://www.ti.com/lit/ds/symlink/tpd4e05u06.pdf) | ESD protection on the encoder cable |
| D1 to D4 | [onsemi BAV199](https://www.onsemi.com/pdf/datasheet/bav199lt1-d.pdf) | Low-leakage clamps on the coil inputs |
| R8 to R11 | [Vishay TNPW0603 499 Ω 0.1 %](https://www.vishay.com/docs/28758/tnpw_e3.pdf) | Matched series resistors on the coil inputs |
| U5 | [TI REF5025](https://www.ti.com/lit/ds/sbos410/sbos410.pdf) | Optional external 2.5 V reference, not fitted |

The full BOM ([`BOM/FDI_RotatingCoilFluxmeter_Board_BOM.csv`](BOM/FDI_RotatingCoilFluxmeter_Board_BOM.csv)) has 135 parts and 45 part numbers. Five of them are not fitted: U5, C23, C24, C25 and C52. Every part carries its manufacturer, MPN and LCSC number in the schematic.

## PCB layout

### Stackup

1.6 mm, 4 layers, JLCPCB JLC04161H-7628.

| Layer | Use |
|---|---|
| F.Cu | Parts. Coil inputs, ADC reference, crystal, charge pump, USB and ADC SPI, all routed over the ground plane |
| In1.Cu | Solid ground plane with no tracks. Cut only at the motor island and under the ISO7741 |
| In2.Cu | +3V3 power plane with no signal tracks. Cut at the motor island |
| B.Cu | Slow signals (LEDs, buttons, I2C, encoder, motor control), C18 to C20 under the ADC, plane vias |

### Design rules

The project carries 83 custom DRC rules in `FDI_RotatingCoilFluxmeter_Board.kicad_dru`. Datasheet sections, application notes and fab limits are cited next to the rules that use them. The main ones:

- Coil inputs run as coupled differential pairs (0.2 to 0.5 mm gap), 1.0 mm from other signals and 2.0 mm from clocks. P and N are laid out symmetrically, because any thermal EMF that differs between them integrates into drift.
- Heat sources (U3, U4, U6, U15, F1) stay at least 10 mm from the coil front end.
- ADC reference and bypass capacitors connect with no vias and at most 5 mm of track.
- The charge pump's flying-capacitor, CP and feedback nodes stay on the top layer with no vias.
- The crystal has a 0.5 mm guard and nothing foreign under it. Its ground ring sits on its own copper patch that joins the main plane at one point, MCU pin 12, following ST AN2867.
- The motor side of the ISO7741 lives in its own island with 2.5 mm clearance and creepage and no plane copper. Nothing runs under the isolator on any layer.
- Power tracks are at least 0.4 mm on the input, 0.3 mm on rails and ground, and may neck to 0.2 mm only inside the courtyards of fine-pitch parts.
- Mounting holes stay unconnected, so the rig frame cannot form a second path between GND and GND_MOT.

### Checks

| Check | Result |
|---|---|
| ERC | 0 violations |
| DRC errors | 0 |
| Schematic parity | 0 issues |
| DRC warnings | 40, all from the advisory length, pair-gap and via-count rules |
| Unconnected items | 13, the cable links J4 to J7 and J6 to J8 between the separate outlines |
| Fab packages | Each board passes DRC on its own with 0 errors and 0 unconnected items. Every Gerber operation and drill hit of the full PCB appears exactly once across the three packages |

## Renders

| Top | Bottom |
|---|---|
| <img src="Assets/renders/top.png" alt="Top side of the PCB" width="420"> | <img src="Assets/renders/bottom.png" alt="Bottom side of the PCB" width="420"> |

<p align="center">
  <img src="Assets/renders/satellite_boards.png" alt="Encoder board and temperature probe" width="700">
</p>

## Measurement and analysis

These diagrams were drawn during the design phase. Where a detail differs from the schematic, the schematic is current.

<details>
<summary>One turn of the fluxmeter, from boot to the PC</summary>
<p align="center">
  <img src="Diagrams/fluxmeter_one_turn_sequence_rev3.png" alt="Sequence diagram of one measurement turn" width="900">
</p>
</details>

<details>
<summary>Analysis of one run: drift, centring and harmonics</summary>
<p align="center">
  <img src="Diagrams/fluxmeter_cases_flowchart_rev3.png" alt="Flowchart of the analysis of one run" width="700">
</p>
</details>

## Repository layout

| Path | Contents |
|---|---|
| `FDI_RotatingCoilFluxmeter_Board/` | KiCad 10 project: schematic, PCB, custom design rules and a VRML model of the board |
| `FDI_RotatingCoilFluxmeter_Board/FDI_Fluxmeter_lib/` | Project library: symbols, footprints and STEP models for every part |
| `Assets/` | Renders, schematic PDF, glTF model of the board and the Blender desk scene |
| `Diagrams/` | Block diagram, measurement sequence and analysis flowchart |
| `BOM/` | Master bill of materials exported from the schematic, with MPN and LCSC numbers |
| `mfg/` | Ready-to-order JLCPCB packages for each board: Gerbers and drill files, BOM and placement |
| `tools/` | `export_fab.py`, which builds everything in `mfg/` from the KiCad files |

## Opening the project

Open `FDI_RotatingCoilFluxmeter_Board/FDI_RotatingCoilFluxmeter_Board.kicad_pro` in KiCad 10.0 or newer. The project library is referenced through `${KIPRJMOD}`, so symbols, footprints and most 3D models load from the repository. The LEDs, JST connectors and SC-70 parts use models from KiCad's standard 3D library.

## Manufacturing

The design is ready to order from JLCPCB with assembly. Each board has its own package in `mfg/`:

| Board | Folder | Placed parts | Assembly side |
|---|---|---|---|
| Main board | [`mfg/main/`](mfg/main) | 123 | Both: C18, C19 and C20 sit on the bottom, under the ADC |
| Encoder board | [`mfg/encoder/`](mfg/encoder) | 4 | Top |
| Temperature probe | [`mfg/temp_probe/`](mfg/temp_probe) | 3 | Top |

Each folder holds three files:

- `<board>_gerbers.zip`: Gerbers and Excellon drill files. Upload this as the PCB.
- `<board>_BOM_JLC.csv`: BOM in JLCPCB's format with LCSC part numbers. Parts that are not fitted (U5, C23, C24, C25, C52) are left out.
- `<board>_CPL_JLC.csv`: placement file. Rotations and centre points are corrected to JLCPCB's part library.

Order every board as 4 layers, 1.6 mm, with the JLC04161H-7628 stackup. Check LCSC stock for the BOM when you order, since it changes from day to day.

### How the packages are made

`tools/export_fab.py` builds all of `mfg/` from the KiCad files and never changes them. Run it with the Python that ships with KiCad 10, from the repository root:

```
"<KiCad 10>/bin/python.exe" tools/export_fab.py
```

The PCB file holds all three outlines, so the script splits it into one board per outline. The ground and 3V3 planes span all three outlines, so the script clips their stored fill to each board instead of refilling. It then exports the Gerbers, drill files and placement with `kicad-cli`, and runs DRC on each board with the project's rules. It stops if any item falls outside the outlines, a board shows a DRC error, a fitted part has no placement or a plane loses any copper.

Rotation and centre corrections:

- **Main board:** the script uses the per-part corrections that were matched to JLCPCB's library by hand. Its output reproduces that hand-made placement file exactly.
- **Encoder board and temperature probe:** these parts follow the same rules as the matching main-board parts. J7 and J8 follow the other JST PH connectors, U13 follows the TSSOP ADC and U14 follows the WSON charge pump.

## License

You can manufacture and use these boards, under the terms in [`LICENSE`](LICENSE):

- Every board must keep its silkscreen as designed, including the name **Badr Obtel** and the QR code.
- Do not claim the design, or any part of it, as your own, and do not republish the files. Link to this repository instead.
- Do not use the design to train, fine-tune or evaluate any AI or machine learning model.

Footprints, symbols and 3D models taken from the KiCad libraries keep their original license, [CC-BY-SA 4.0](https://www.kicad.org/libraries/license/).

## Feedback

Comments and questions are welcome, especially from people who work on magnetic measurements. Open an issue, or get in touch through [badrium.dev](https://badrium.dev).

## Author

Badr Obtel, [badrium.dev](https://badrium.dev)
