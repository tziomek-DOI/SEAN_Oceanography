# OC Station Metadata Form - Help

This form records the station details for each CTD cast during a survey. The records are saved on this computer as you go, and later exported to a CSV file that the `write_metadata_to_hex_files.ps1` tool uses to write the details into the CTD `.hex` files.

## A normal day on the water

1. Start the app with `oc_station_metadata_form.bat`.
2. Fill in the **Cruise details** (Cruise, Vessel, Observer, CTD#, Dump#). Tick **Lock Cruise Details** so they stay put for the rest of the day.
3. If you have a GPS connected, pick it in the **COM Port** list and click **Connect GPS** (see "GPS" below). You can also type the position by hand.
4. At each station: fill in **Cast#**, **Station**, the two depths, then click **Get Current Coordinates** (or type the position), add comments if needed, and click **Submit**.
5. Leave the app running and repeat at the next station.

**There is no Save button, on purpose.** Every **Submit** and every **Update record** is written to the records file at once (the status bar says "Record saved"), and one line is added to the running CSV. You do not need to do anything else to keep your records safe while the app is running. If a save ever fails, a message says so and your records stay on screen.

## Starting a new survey: use Save As

The app always starts with the **default records file**. The window title says "(default file)" when you are using it. A yellow notice in the status bar (bottom of the window) stays visible for as long as you are using it, and goes away once you use Save As or load a named file.

At the start of a survey, use **File > Save Data File As...** and give the file a name that tells you which survey it is. After that, every Submit goes into that named file. The default file is then left alone.

Once you have used Save As, the default file is emptied, so the next time the app starts the list on the right is empty and ready for a new survey. Each survey (normally one per month) is its own file.

If you close the app while still using the default file, the app reminds you to use Save As.

**If you closed the app by accident** (or want to carry on another day): start the app again, then use **File > Recent Files** and pick your survey file. Check the window title to see which file you are in.

**If you closed the app without Save As:** nothing is lost. At the next start the app moves those records to a file named `oc_station_metadata_records_<date and time>.json`, tells you so, and starts with an empty list. Open that file from **File > Recent Files** to carry on, and use Save As to give it a proper name.

## Editing a record

Click a record in the list on the right. Its values come back into the form, the box title says "editing cast ... / station ...", and the button says **Update record**. Change what you need and click **Update record**. The time of the original record is kept.

- To start a new record instead of editing, click **Clear fields**.
- Records cannot be deleted in the app. If a record has to be removed, the PI can edit the saved file later.

## What the limits are

The limits match the OC database, so the data can be loaded later without problems. They cannot be changed in the app.

| Field | Rule |
|---|---|
| Cruise | up to 50 characters |
| Vessel | up to 24 characters |
| Observer | up to 200 characters in total. Separate several names with commas. **The first observer in the list is the one stored in the database**, and that entry must be 50 characters or fewer. |
| CTD# | one of the numbers in the dropdown |
| Dump# | exactly 4 digits, with a leading zero if needed (for example 0135) |
| Cast# | a number from 0 to 199 |
| Station | 1 or 2 letters or digits, chosen from the list. Numbers are padded to two digits (5 becomes 05). Letters are used as typed (M1). |
| Fathometer / Target depth | whole metres, 1 to 999 |
| Comments | up to 512 characters. A line break counts as 2 characters. The counter under the box shows how many you have used. |

**Use plain keyboard characters only.** Accented letters, degree signs and other special characters are not supported (the later steps do not expect them). Write "deg" instead of a degree sign.

A box with a red border did not pass its check. The message lists everything that needs fixing.

## Position, time and the GPS

- The record's time is the moment you click Submit (UTC).
- If the coordinates came from the GPS and are **more than 60 seconds old** when you click Submit, the app asks what to do: **Use current position** (refreshes the boxes, then click Submit again), **Submit anyway**, or **Cancel**. The vessel drifts while you work, so refresh the position just before Submit when you can. Typed coordinates are never checked this way.
- **Get Current Coordinates** only works while the GPS has a recent fix. If it says the position is old, the GPS may have lost its fix: look at the status in the lower right corner.

### Connecting the GPS

1. Choose the GPS in the **COM Port** list. If it is not there, plug it in and use **GPS > Refresh COM Ports**.
2. Choose the **baud rate**. If you do not know it, choose **Auto**: the app tries each rate until it finds GPS data and tells you which one worked. Rates that are not in the list can be entered with **Other...**.
3. Click **Connect GPS**.

Good to know about Bluetooth GPS receivers:
- The receiver may stay in the COM Port list after you switch it off. Windows keeps the port as long as the receiver is paired. If you click Connect and it is off, the app says it could not open the port.
- The baud rate makes no difference on a Bluetooth link, so almost any choice connects. A USB GPS or a ship's NMEA feed does care, so use **Auto** there if you are unsure.

The button colour and the text in the lower right corner show the state:

| Colour / text | Meaning |
|---|---|
| Red, "Connect GPS" | not connected |
| Amber, "Connecting..." | looking for GPS data |
| Amber, "NMEA data detected ... waiting for a position fix" | the GPS is talking but has no position yet. This can take a few minutes after power-up. Wait. |
| Green, "GPS fix" | you have a position |
| Amber, "GPS fix lost" or "No data from the GPS" | the position has not updated for about 10 seconds |

If nothing is found, the message lists the likely causes: wrong COM port, GPS switched off, or another program (such as SeaLog) is using the port. Close the other program and try again.

The app reads the standard NMEA 0183 position sentences (RMC), from a USB puck, a Bluetooth GPS that shows up as a COM port, or the vessel's navigation system.

## Where my files are

Use the menus, you do not need to look for the folders yourself:

- **File > Open Data Folder**: your records and the running CSV (`oc_station_metadata_records.csv`).
- **Settings > Open Config Folder**: your settings files.
- **Help > Open Log Folder**: the log files.

On computers where Python came from Company Portal, Windows may keep these folders under `...\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.12_...\LocalCache\Local\oc_station_metadata_form\`. The menu items open the right place either way.

The **running CSV** gets one new line every time you Submit, including edits (the older line stays as a backup). It keeps growing across surveys. For the hex tool, use **File > Export CSV File**, which writes a clean file with one line per record.

## Handing the records to the hex tool

1. **File > Export CSV File.** The app checks the records first and warns about anything that would stop the hex tool (for example the same station and cast twice). Save the CSV wherever you like.
2. Double-click **write_metadata_to_hex_files.bat** in the app folder.
3. A window opens: open the **folder with the .hex files** (the files are listed so you can see you are in the right place) and click Open. You can type or paste a folder path in the File name box. A second window opens: choose the **CSV file**. Both windows start in the places you used last time.
4. Check the summary and press Enter. The updated copies are written to a `hex_files_with_metadata` folder inside the .hex folder. Your original `.hex` files are never changed.
5. The log file, `write_metadata_to_hex_files.log`, is in `%LOCALAPPDATA%\write_metadata_to_hex_files\` (type that into the address bar of a File Explorer window). The script also prints the location when it starts.

If you are comfortable with PowerShell you can also run `src\write_metadata_to_hex_files.ps1 <hex folder> <the exported CSV>` yourself.

## Settings

- **Settings > Edit Config** changes the coordinate ranges, the GPS baud rate list and the GPS timing. The app checks the text and will not save it if something is wrong. Lines that begin with `#` are comments: leave them as they are.
- **Settings > Edit Stations** changes the station list (one per line, 1 or 2 letters or digits).
- **Settings > Refresh Styles** reloads colours and fonts after you edit the style file.

## If something goes wrong

- A message says "Something went wrong": your saved records are not affected. Note what you were doing and send the newest file from **Help > Open Log Folder** to the developer.
- The running CSV cannot be written (usually because it is open in Excel): close Excel. The record itself was still saved.
- A damaged records file: the app offers the backup copy from the previous save, and renames the damaged file instead of deleting it.
- "Some entries could not be used": the file had records the app could not read. A copy of the original file was kept next to it.
