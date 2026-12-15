# Trying the open driver on a real Brother ink-tank printer

For an owner of one of the 37 models listed in RESULT.md who uses a Mac.
Nothing here has been tried on a real printer yet: that is what this test is for.
It uses one sheet of paper.

## 1. Install
1. Get `DriverForAnything-Brother-InkTank-0.2.pkg`.
2. It is not signed, so macOS blocks it the first time. Double-click it, click
   **Done** on the warning, then open **System Settings > Privacy & Security**,
   scroll down and click **Open Anyway** next to the package's name. (Since
   macOS 15, right-click > Open no longer gets past this warning.) Follow the
   installer. It asks for your Mac password because it adds files under
   `/Library/Printers`.

## 2. Add the printer
1. Connect the printer by USB (or have it on the same Wi-Fi).
2. Open **System Settings > Printers & Scanners > Add Printer, Scanner or Fax...**
3. Pick the printer. Under **Use**, choose **Select Software...**, type the
   model number, and pick **Brother <your model> open** (the name ends in "open").
4. Click **Add**.

## 3. Print one test page
1. Open any short document (or this page) and press **Cmd-P**.
2. Choose the printer you just added, **Plain Paper**, **Normal** quality,
   **one copy**, and print.

## 4. Tell us what happened
Any of these is useful, good or bad:
- Did paper come out? Is the text where you expected, and the right size?
- Does colour look right? Try once more with **Colour: Black and White**.
- If nothing printed: copy the last 50 lines of the printing log.
  In Terminal: `log show --last 10m --predicate 'process == "cupsd"' | tail -50`
- Your printer model and macOS version.

## 5. Remove it (any time)
In Terminal: `sudo bash /Library/Printers/DriverForAnything/uninstall.sh`,
then remove the printer in **Printers & Scanners**.

## What could go wrong, honestly
- The printer might reject the job or print nothing. That costs a sheet of
  paper at most.
- The page might be shifted by a few millimetres.
- macOS might not pick the driver by itself; choosing it by hand (step 2.3) is
  the normal fix.
