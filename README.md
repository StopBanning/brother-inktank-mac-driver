# Open Mac driver for Brother ink-tank printers

A free, open-source driver that lets a Mac print to Brother ink-tank printers
(DCP-T and MFC-T series) from any app's normal Print menu. It runs natively
on Apple-chip Macs and also on Intel Macs, and it doesn't need Rosetta.

> **Status: never tested on a real printer.** Every check that can run without
> a printer passes (below). If you own one of these printers, one test sheet
> would help a lot: see [TESTING-ON-A-REAL-PRINTER.md](TESTING-ON-A-REAL-PRINTER.md).

## Who it's for
Mostly owners of the models with **no AirPrint**: DCP-T220, T225, T226,
T420W, T425W, T426W and T428W. Brother tells Mac owners of these to use the
iPrint&Scan app. Brother's older Mac driver for them (Inkjet19, 2021) is
built for Intel only. It runs through Rosetta, which Apple says stops working
for most apps in macOS 28.

It also covers 30 more models (DCP-T230/T236, T430W to T835DW, MFC-T920DW to
T980DW, MFC-J4335DW, MFC-J1010DW, DCP-J1050DW). Most of those have AirPrint
and already print from a Mac without any driver.

## Install
Download the `.pkg` from Releases, then follow
[TESTING-ON-A-REAL-PRINTER.md](TESTING-ON-A-REAL-PRINTER.md). The installer is
unsigned, so macOS asks you to allow it in System Settings > Privacy &
Security. To remove it, run
`sudo bash /Library/Printers/DriverForAnything/uninstall.sh`.

## How it was made
Brother publishes Linux drivers for these printers under a licence that allows
copying, changing and sharing. We ran Brother's Linux driver as a black box,
for every setting of every model, and recorded what it sends to the printer
(`keys.json`). This driver was then written to send exactly the same bytes.
Brother's program was never opened or copied, only run.

## Related projects
- **[farafonoff/Brother-DCP-T230-MacOS-driver](https://github.com/farafonoff/Brother-DCP-T230-MacOS-driver)**:
  a native Mac driver for the DCP-T230, used by owners on real printers. It
  sends the same printer language (PJL around PWG raster). That is the
  best real-world sign so far that this approach prints. If you own a
  DCP-T230, it is the tried-and-tested choice.
- [vituxdxd/brother-dcpt230](https://github.com/vituxdxd/brother-dcpt230) (Linux) and
  [swissnp/dcpt230-portable](https://github.com/swissnp/dcpt230-portable)
  (Linux, Raspberry Pi): open drivers for the same printer family.
- [kuzmin-no/Brother_DCP-T426W](https://github.com/kuzmin-no/Brother_DCP-T426W):
  how to use Brother's older Mac driver with the T426W (Intel-only, needs Rosetta).

## The checks (all against Brother's own Linux driver)
| Check | Result |
|---|---|
| Job and page headers, every single setting of every model | 2,340 of 2,340 identical |
| Mixed settings never seen before | 296 of 296 identical |
| Every paper size through macOS's own print chain, all 37 models | 1,369 jobs identical |
| A fake network printer on the same Mac (Apple's own `socket` back-end) | 9 of 9 checks |
| Deliberate breaks (a wrong setting, different line packing, a changed byte) | all caught |

Run the first check yourself, with no Linux box needed:

```bash
cc -O2 -Wno-deprecated-declarations -o rastertobrpwg rastertobrpwg.c -lcups -lcupsimage
python3 make_ppds.py
python3 verify.py 0
```

The other checks need Brother's Linux driver in a Linux container (`fetch_keys.sh`).
Details, and everything that is **not** shown, are in [RESULT.md](RESULT.md).

## Not shown
- Printing on a real printer, over USB or over IPP/Bonjour.
- Two paper sizes (184x260 mm, 197x273 mm) are left out on purpose, because
  Brother's own driver mangles them.

## Licence
MIT (see LICENSE). `keys.json` and `fake-printer-pages/` are recordings of
the output of Brother's Linux driver, which Brother's licence allows to be
shared. Brother is a trademark of Brother Industries, Ltd. This project is not
affiliated with Brother.
