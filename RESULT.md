# Brother ink-tank and inkjet printers: an open Mac driver (28 Nov 2026)

## In one paragraph
An open driver that lets a Mac print to 37 Brother printers: 34 ink tanks and
3 inkjets. It was
built by running Brother's own Linux driver as a black box and matching what it
sends, byte for byte. Every check that can be done without a printer passes,
including whole print jobs that go through macOS's own print system. It is
packaged as a normal Mac installer. **No real printer has printed with it yet.**

## What is here
| File | What it is |
|---|---|
| `rastertobrpwg.c` | The filter macOS calls when you press Print (C, Apple's own printing headers) |
| `ppd/` | 37 settings files, one per model, generated from Brother's own output |
| `dist/DriverForAnything-Brother-InkTank-0.2.pkg` | Mac installer (Apple silicon + Intel, unsigned, 47 KB). Built, inspected, **not installed** |
| `keys.json` | The answer keys: Brother's own output for every model and setting (2,495 runs, 44 models) |
| `rotation.json` | Which paper sizes Brother turns upside down, per model (1,443 checks); `same_lines.json`: how many identical rows Brother packs together |
| `fetch_keys.sh`, `harness.py`, `find_rotation.py`, `geometry.py` | How the answer keys and paper sizes were collected |
| `make_ppds.py`, `make_pkg.sh` | Build the settings files and the installer |
| `verify.py`, `test_filter.sh`, `test_all_sizes.sh` | The checks |
| `test_fake_printer.sh`, `pwg_decode.py` | The fake-printer test, and a decoder that turns a job back into page images (what the printer would do) |
| `fake-printer-pages/` | The three pages as the fake printer received them, decoded to PNG |

## Models covered (37)
DCP-T220, T225, T226, T230, T236, T420W, T425W, T426W, T428W, T430W, T435W,
T436W, T439W, T520W, T525W, T530DW, T535DW, T536DW, T580DW, T583DW, T720DW,
T725DW, T730DW, T735DW, T780DW, T820DW, T825DW, T830DW, T835DW, MFC-T920DW,
T925DW, T930DW, T935DW, T980DW.
Inkjets (added 28 Nov morning): MFC-J4335DW, MFC-J1010DW, DCP-J1050DW.

## The checks, all against Brother's own Linux driver
| Check | Result |
|---|---|
| Job header and page header, every single setting of every model | 2,340 of 2,340 identical |
| Mixed settings never seen before, sent to Brother's driver live (8 per model) | 296 of 296 identical |
| Whole print jobs (DCP-T536DW): ten test pages, a two-page job, two black-and-white jobs, Letter and A4 pages from macOS | 16 of 16 identical |
| The whole macOS print chain: macOS's own `cupsfilter` reads our settings file and calls our filter (A4 grey fine, Letter glossy, borderless A4) | 3 of 3 identical |
| Every paper size through the whole macOS print chain, all 37 models (rebuilt filter) | 37 of 37 identical on every model (1,369 jobs) |
| Apple's own checker on the 37 settings files (also inside the installer) | 37 pass |
| **Fake printer (29 Nov):** a job goes through macOS's print chain, our filter and Apple's own network back-end (`socket`, port 9100) to a fake printer on this Mac (DCP-T420W, a no-AirPrint model; A4 text, Letter colour chart, Letter black-and-white Fine) | 9 of 9 checks: bytes arrive unchanged; equal to Brother's own driver; decoded, each page is the page macOS drew. Deliberate breaks (one byte changed; job cut short) fail 6 of 9 and 9 of 9 |
| Deliberate breaks: a wrong word in a settings file; a filter that packs lines differently | both caught |
| The inkjets before their row-packing fix (an accidental break) | 0 of 37 paper sizes matched, on each of the 3 |

## Things the checks found (each was a failed check first)
1. macOS hands a filter only the printable part of the page; Brother sends the
   whole sheet. The filter places the picture on a white sheet of Brother's exact size.
2. Brother states the page size in points, and for two sizes it is not simple
   rounding. The exact figures are in the settings files.
3. For borderless paper Brother moves one header line.
4. 455 headers failed at first: some models accept paper sizes that Brother's
   own settings file for that model does not list.
5. **Borderless A4 bug (fixed):** Brother's settings files round the printable
   area up, so macOS drew a page one dot taller than the sheet and the filter
   grew the sheet. Brother's own filter crashed on that page. Printable areas
   are now clamped to the sheet, and the filter crops instead of growing.
6. **Brother turns two Japanese envelope sizes upside down** (Chou 3, Chou 4).
   Its exact rule, measured: output row r = input row H − r, mirrored. The
   filter now does the same. Found only by the every-paper-size check.
7. **Two sizes are broken in Brother's own driver** (184×260 mm and 197×273 mm):
   it sends an A3-sized sheet labelled A4 and moves the picture. They are left
   out of our settings files instead of being copied.
8. For envelope You 4, Brother's sheet is 100 rows taller than its own paper
   table and it fills the extra rows with ink. We keep the picture and fill
   them with white.

9. **The inkjets pack rows differently.** Their headers matched at once, but
   every whole job differed: Brother's ink-tank filter packs at most 2
   identical rows under one repeat byte, its inkjet filter up to 256 (the PWG
   limit). Measured per model (`same_lines.json`) and set in each settings
   file (`brSameLines`); the ink-tank files are unchanged.
10. **Brother's grey rounding (found by the fake-printer test, 29 Nov).**
    Brother's filter only accepts colour pages, so black-and-white answer keys
    hand it the grey page as R=G=B. Its own colour-to-grey rule then rounds 26
    of the 256 grey levels down by one (23 to 22, 41 to 40, ...). Earlier tests
    used text pages that never hit those levels. Our filter keeps macOS's grey
    as it is; for black-and-white jobs the test checks that the headers are
    identical and that every pixel difference is exactly Brother's rounding.

## Who needs this (measured 28 Nov midday, Brother's own macOS 26 pages)
Brother's download page for each model (region "Others", macOS 26) says:
- **No AirPrint, "Use Brother iPrint&Scan to print"**, with no Mac printer
  driver offered: DCP-T220, T226, T420W, T426W. These owners cannot print from
  an app's Print menu on a current Mac. This is who the driver is for.
- **"We recommend using AirPrint"**: DCP-T430W, T436W, T520W, T536DW, T720DW,
  T730DW, T820DW, T830DW, MFC-T920DW, T930DW. These print without any driver.
- The other 23 are sold in other regions and their pages were not found.
  My guess: the USB-only T225/T230/T236 and the Wi-Fi T425W/T428W match their
  no-AirPrint siblings, and the rest match their AirPrint siblings. That makes
  about 9 of the 37 models that actually need this driver (4 confirmed).

**Correction, 14 Dec: Brother does have an older Mac driver, and it is
Intel-only.**
- What it is: Brother's `Brother_PrinterDrivers_Inkjet19` package (v4.1.2,
  Aug 2021, signed and notarized by Apple). Source:
  `brother.cn/project/d2/Brother_PrinterDrivers_Inkjet19_101.dmg`, 913,546
  bytes, SHA-256 `590b2ea8…706dd`.
- Models it covers: **DCP-T220, T225, T420W, T425W, T428W**. Owners of the
  T226 and T426W use it by picking a sibling's entry (kuzmin-no/Brother_DCP-T426W).
- So "no Mac driver at all" was wrong for these models. Brother's download
  pages did not offer the package; owners found it on a Chinese mirror.
- **Its two programs are Intel-only** (`rastertobrother220`,
  `commandtobrother`: "Mach-O 64-bit executable x86_64"). That was read from
  the file headers, which is what Finder's "Kind" shows; nothing was
  disassembled. On an Apple-chip Mac they need Rosetta.
- **The Rosetta deadline:** Apple says macOS 27 is the last version with full
  Rosetta, so these programs stop working in macOS 28 (MacRumors, 10 Jun
  2026; Six Colors, Aug 2026). Ours is built for both chips (checked: arm64).
- **Brother's licence:** it forbids copying beyond one backup, changing,
  and reverse engineering. The package was not installed and not run. It was
  downloaded, its file list and licence were read, and it was deleted.

Earlier notes, partly superseded by the above:
- Brother's own pages for these models are built in the browser and could not
  be read, so whether Brother offers a current Mac driver for each was **not checked**.
- AirPrint: Brother has AirPrint pages for the DCP-T430W series and DCP-T830DW,
  and retailers list AirPrint for the DCP-T720DW. An Apple forum user says the
  DCP-T420W has no AirPrint, and Brother's AirPrint pages skip it. So Wi-Fi
  models of the newer families probably print from a Mac without any driver;
  the USB-only models (DCP-T2xx) and the T42x Wi-Fi models probably do not.
  Whether the USB models speak "IPP over USB" was not checked.
- Owners on Apple's forums ask for Mac drivers for the T420W, T425W and T780DW.

## Prior art (found 28 Nov; read before claiming anything)
- **vituxdxd/brother-dcpt230** (GPL-2.0, Oct 2026, 0 stars): an open Linux
  (Arch) driver for the DCP-T230, one of our 34. Its PROTOCOL.md documents the
  same format, including the grey formula and the meaning of each field in
  the settings code. It also says the printer accepts 600 dpi, which
  Brother's driver never sends. So **the format itself was already public**.
  What is new here: macOS, 34 models, every setting and paper size checked
  against Brother, and the paper-size quirks above.
- **kar200/brother_brhbp** (MIT, Nov 2026) works on Brother's older "BRHBP"
  language, from disassembling Brother's Windows driver, with real printing.
- **Lulzx/brother-hl-l2440dw** (Sep 2026): the same idea for a Brother laser.

## What this does NOT show
- **No real printer has printed anything.**
- Whether the three inkjets already print from a Mac without a driver
  (AirPrint) was not checked.
- Sending the data to the printer: the network route through Apple's own
  `socket` back-end (port 9100) was tested against a fake printer on this Mac
  (`test_fake_printer.sh`, 29 Nov). Not tested: USB, the IPP and Bonjour
  routes (Apple lets only the system run those back-ends), macOS's scheduler
  (`cupsd`, which only queues jobs), and whether a real printer accepts the job.
- The installer was never run. It needs an administrator password, and with no
  printer here it would prove little. Unsigned, so macOS will warn before opening it.
- The model name the printer reports over USB was guessed ("DCP-T536DW"); if it
  differs, macOS will not pick the driver by itself and the owner picks it by hand.
- Where the picture lands on paper is worked out, not seen.
- 600 dpi (claimed by vituxdxd) is not offered.
- The 7 older models (DCP-T310, T510W, T710W, MFC-T810W, T910DW, T4500DW,
  HL-T4000DW) speak BRHBP and are not covered.

## How to repeat the checks
    colima start --vm-type vz --vz-rosetta --cpu 2 --memory 3
    bash brother-inkjet/fetch_keys.sh            # ~10 min, rebuilds keys.json
    docker run --rm -i --platform linux/amd64 brother-key python3 - < brother-inkjet/geometry.py > brother-inkjet/geometry.json
    python3 brother-inkjet/find_rotation.py      # ~2 min, rebuilds rotation.json and same_lines.json
    python3 brother-inkjet/make_ppds.py
    python3 brother-inkjet/verify.py 8
    bash brother-inkjet/test_filter.sh
    bash brother-inkjet/test_all_sizes.sh dcpt536dw   # or any model; all 34 passed on 28 Nov
    bash brother-inkjet/make_pkg.sh
    colima stop
