<# 
.SYNOPSIS

Updates the CTD downloaded .hex files with metadata from each station, via the CSV file from the 'oc_station_metadata_form' app.

.DESCRIPTION

- Reads the survey and station metadata CSV file.
- Finds the matching .hex file, updates the .hex file metadata, and writes the updated content to a new file, preserving the original.

.VERSION
1.3

.LASTMODIFIED
07-DEC-2026

.EXAMPLE

# With no arguments: two file dialogs open (choose the .hex folder, then the CSV file).

PS c:\> .\write_metadata_to_hex_files.ps1

# Assumes the script is in the current/working directory.

PS c:\> .\write_metadata_to_hex_files.ps1 <hex_dir> <metadata_csv_file>

PS c:\> .\write_metadata_to_hex_files.ps1 c:\oc\hex_files\ c:\oc\csv_files\oc_station_metadata.csv

.INPUTS

.PARAMETER 
    The directory containing the source .HEX files.

.PARAMETER 
    The full path and filename of the CSV file containing the survey and station metadata.

.OUTPUTS
    Return a code = 0 if program ran successfully. Any value other than 0 means an error occurred.

.NOTES
    Any errors that occur should display an associated message in the terminal window.

    Version 1.3 (2026-12-07):
    - Started with NO arguments, the script opens two standard Windows Open dialogs: first the folder with the
      .hex files (open the folder and click Open; a path can be typed in the File name box), then the CSV file. The dialogs start in the folders used last time (remembered in
      %LOCALAPPDATA%\write_metadata_to_hex_files\last_folders.txt; if that cannot be written, nothing
      else is affected). The very first time, the dialogs start in %LOCALAPPDATA%\oc_station_metadata_form\data
      (or %LOCALAPPDATA% if that does not exist). Started with two arguments, it works exactly as in 1.2.
    - New exit code -4 = nothing was chosen in a dialog (cancelled).
    - The log file is now %LOCALAPPDATA%\write_metadata_to_hex_files\write_metadata_to_hex_files.log (it was written
      into the current folder). It falls back to the temp folder if that cannot be written.

    Version 1.2 (2026-12-04):
    - Stations may be letters/digits, 1-2 characters (for example 'M1'). All-digit stations are padded
      to 2 digits ('5' -> '05'); anything else is used as typed, in upper case.
    - The CSV is checked completely before any .hex file is touched. Every problem found is reported
      together (row numbers count the data rows, the header line is not counted).
    - A failed write of one .hex file no longer stops the remaining files.
    - The exit code is now returned to the caller: 0 = success, -1 = error (nothing or not everything
      processed, see the log), -2 = some .hex files could not be written, -3 = wrong number of arguments.
    - The observer name written to the .hex file has leading/trailing spaces removed.

#>

class HexFileMetadata {
    [string] $_hex_file_dir
    [string] $_metadata_csv
    [object[]] $_merged_data
    [string] $_yyMM
    [bool] $_is_production
    [int] $_matched_recs_count
    [int] $_unmatched_recs_count
    [int] $_failed_recs_count

    # Constructor:
    HexFileMetadata([string]$hex_file_dir, [string]$metadata_csv) {

        $this._merged_data = @()
        $this._hex_file_dir = ""
        $this._metadata_csv = ""
        $this._yyMM = ""
        $this._is_production = $false
        $this._matched_recs_count = 0
        $this._unmatched_recs_count = 0
        $this._failed_recs_count = 0

        if (Test-Path $hex_file_dir) {
            $this._hex_file_dir = Convert-Path $hex_file_dir
        } else {
            throw "Invalid .hex files directory: '$($hex_file_dir)'."
        }

        if (Test-Path $metadata_csv) {
            $this._metadata_csv = Convert-Path $metadata_csv
        } else {
            throw "Metadata CSV file Not Found: '$($metadata_csv)'."
        }
        
    } # end CTOR HexFileMetadata

    [string] NormalizeString([string]$value) {
        if ($null -eq $value) { return $null }
        return $value.Trim()
    }

    # A station is 1-2 letters/digits. All-digit stations are padded to 2 digits ('5' -> '05');
    # anything else (for example 'm1') is used as typed, in upper case ('M1').
    [string] NormalizeStation([string]$value) {
        if ($null -eq $value) { return '' }
        $s = $value.Trim()
        if ($s -match '^\d+$') {
            if ($s.Length -lt 2) { return $s.PadLeft(2, '0') }
            return $s
        }
        return $s.ToUpper()
    }

    [PSCustomObject] NormalizeRow([PSCustomObject]$row) {

        foreach ($prop in $row.PSObject.Properties) {
            if ($prop.Value -is [string]) {
                $prop.Value = $this.NormalizeString($prop.Value)
            }
        }

        $row.ctd = [int]$row.ctd
        $row.dump = [int]$row.dump
        $row.cast = [int]$row.cast
        $row.station = $this.NormalizeStation($row.station)

        $row.decimalLatitude = [double]$row.decimalLatitude
        $row.decimalLongitude = [double]$row.decimalLongitude

        return $row
    }

    [void] ValidateRow([pscustomobject]$row, [int]$index) {

        if (-not $row.eventDate) {
            throw "Row $($index): Missing eventDate"
        }

        try {
            [datetime]::Parse($row.eventDate) | Out-Null
        } catch {
            throw "Row $index (Station $($row.station), Cast $($row.cast)): Invalid eventDate '$($row.eventDate)'"
        }

        if ($row.decimalLatitude -lt -90 -or $row.decimalLatitude -gt 90) {
            throw "Row $index (Station $($row.station), Cast $($row.cast)): Invalid latitude '$($row.decimalLatitude)'"
        }

        if ($row.decimalLongitude -lt -180 -or $row.decimalLongitude -gt 180) {
            throw "Row $index (Station $($row.station), Cast $($row.cast)): Invalid longitude '$($row.decimalLongitude)'"
        }

        if (-not $row.station) {
            throw "Row $index (Timestamp $($row.eventDate)): Missing station"
        }

        if ($row.station -notmatch '^[A-Z0-9]{1,2}$') {
            throw "Row $index (Cast $($row.cast)): Invalid station '$($row.station)' (must be 1 or 2 letters or digits)"
        }
    }

    <# function LoadCsvData
     # Loads the data collected and exported into the metadata CSV file.
     # The loaded data is saved in an array class variable, and used later.
     #>
    [void] LoadCsvData() {

        $csvData = @(Import-Csv -Path $this._metadata_csv)

        if ($csvData.Count -eq 0) {
            throw "The metadata CSV file has no records: '$($this._metadata_csv)'."
        }

        # The columns written by the 'oc_station_metadata_form' app (do not rename them there):
        $requiredColumns = @('eventDate', 'cruise', 'vessel', 'observers', 'ctd', 'dump', 'cast', 'station',
                             'fathometer_depth', 'target_depth', 'decimalLatitude', 'decimalLongitude', 'fieldNotes')
        $presentColumns = @($csvData[0].PSObject.Properties.Name)
        $missingColumns = @($requiredColumns | Where-Object { $presentColumns -notcontains $_ })
        if ($missingColumns.Count -gt 0) {
            throw "The metadata CSV is missing column(s): $($missingColumns -join ', '). Export it again from the form."
        }

        $processedData = @()
        $problems = @()

        # Check every row and collect ALL the problems, so they can be fixed in one pass.
        for ($i = 0; $i -lt $csvData.Count; $i++) {

            $rowNumber = $i + 1   # data rows, the header line is not counted

            try {
                $row = $this.NormalizeRow($csvData[$i])
            } catch {
                $problems += "Row $($rowNumber): $($_.Exception.Message)"
                continue
            }

            try {
                $this.ValidateRow($row, $rowNumber)
            } catch {
                $problems += $_.Exception.Message
                continue
            }

            # Use datetimeoffset to prevent possible implicit conversion to local time:
            #$dt = [datetime]::Parse($row.eventDate)
            $dto = [datetimeoffset]::Parse($row.eventDate)
            $dt = $dto.UtcDateTime

            $processedData += [PSCustomObject]@{
                Cruise              = $row.cruise
                Vessel              = $row.vessel
                Observer            = $row.observers
                'CTD#'              = $row.ctd
                'Dump#'             = $row.dump
                'Cast#'             = $row.cast
                Station             = $row.station
                Latitude            = $row.decimalLatitude
                Longitude           = $row.decimalLongitude
                #'Date GMT'          = $dt.ToString("MM/dd/yyyy")
                'Date GMT'          = $dt.ToString("yyyy/MM/dd")
                'Time GMT'          = $dt.ToString("HH:mm")
                'Fathometer Depth'  = $row.fathometer_depth
                'Target Depth'      = $row.target_depth
                Comments            = $row.fieldNotes
            }
        }

        $duplicates = @($processedData |
            Group-Object Station, 'Cast#' |
            Where-Object { $_.Count -gt 1 })

        foreach ($dup in $duplicates) {
            $problems += "Duplicate station/cast combination (station, cast) = ($($dup.Name)) appears $($dup.Count) times."
        }

        if ($problems.Count -gt 0) {
            throw ("The metadata CSV has $($problems.Count) problem(s). No .hex files were changed. Fix the CSV and run again:`n" +
                   ($problems -join "`n"))
        }

        $this._merged_data = $processedData
    }

    <# function MatchHexFiles
     # Uses the metadata from the merged data to locate the associated .hex files.
     # When a match is found, it will call another function to update the file metadata.
     #>
    [void] MatchHexFiles() {

        $HexFolder = $this._hex_file_dir
        $records = @()
        $records = $this._merged_data
        $tempRow = $null

        if (-not $records -or $records.Count -eq 0) {
            Log-Message "error" "No records found in the merged data."
            return
        }

        Log-Message "info" "Processing $($records.Count) records..."

        foreach ($row in $records) {
            $tempRow = $row # used for logging error info
            try {
                # Parse date and extract YYMM
                # Note that this only works if the .hex files were downloaded during the same month as the survey was conducted.
                # For now, this matching is disabled. Instead, the YYMM of the .hex files will be obtained by parsing the first
                # .hex file in the directory. The assumption is all files were downloaded during the same month/year.
                #Write-Host "Parsing date '$($row.'Date GMT')'..."
                #$date = [datetime]::ParseExact($row.'Date GMT', 'M/d/yyyy HH:mm', $null) # Keep in case this is useful later, otherwise remove/comment.
                #$yymm = $date.ToString("yyMM")
                
                # This only needs to be done once, if we assume all files have the same yyMM.
                #$yymm = GetYearMonthFromFilename
                #$yyMM = $this._yyMM

                # Pad fields
                $ctd    = $row.'CTD#'
                $dump   = "{0:D4}" -f [int]$row.'Dump#'
                $cast   = "{0:D3}" -f [int]$row.'Cast#'
                $station = $this.NormalizeStation($row.'Station')

                #$dateUTC = [datetime]::ParseExact($row.'Date GMT', 'MM/dd/yyyy', $null)
                $dateUTC = [datetime]::ParseExact($row.'Date GMT', 'yyyy/MM/dd', $null)
                $timeUTC = [datetime]::ParseExact($row.'Time GMT', 'HH:mm', $null)
                $expectedFilename = "$($dateUTC.ToString('yyMM'))_$($ctd)_$($dump)_$($cast)_$($station).hex"
                $expectedPath = Join-Path $HexFolder $expectedFilename
                Log-Message "info" "Expected filename (station $($station): $($expectedPath)"

                if (Test-Path $expectedPath) {
                    Log-Message "info" "✅ Found: $expectedFilename"
                    $this._matched_recs_count++

                    # Construct a hashtable with all the necessary data:

                    # Note: For now we will grab the first observer in the array.
                    #$observers = $row.Observers -split "," | ForEach-Object { $_.Trim() }
                    $observers = $row.Observer -split ","
                    Log-Message "info" "################ $dateUTC ######################"
                    Log-Message "info" "################ $timeUTC ######################"
                    # Need to convert the local date/time variables into UTC:
                    #$dateUTC = $null
                    #$timeUTC = $null

                    $updatedFields = @{
                        "Vessel" = $row.Vessel
                        "CTD#" = $ctd
                        "Dump#" = $dump
                        "Observer" = $observers[0].Trim()
                        "Cast#" = $cast
                        "Station" = $station
                        "Latitude" = $row.Latitude
                        "Longitude" = $row.Longitude
                        #"Date GMT" = $dateUTC.ToString("MM/dd/yyyy") # Need to reformat, currently '5/30/2025 20:00'
                        "Date GMT" = $dateUTC.ToString("yyyy/MM/dd") # Need to reformat, currently '5/30/2025 20:00'
                        "Time GMT" = $timeUTC.ToString("HH:mm") # Need to reformat, currently '8:24'
                        "Fathometer depth" = $row.'Fathometer Depth'
                        "Cast target depth" = $row.'Target Depth'
                        "Comments" = $row.Comments
                    }


                    if (-not $this.WriteHexFileMetadata($expectedPath, $updatedFields)) {
                        Log-Message "error" "The call to WriteHexFileMetadata failed on file '$($expectedFilename)'."
                        $this._failed_recs_count++
                        # Carry on with the remaining records.
                    }
                } else {
                    Log-Message "warning" "❌ No match for station $($station), cast $($cast): expected file '$($expectedFilename)'"
                    $this._unmatched_recs_count++
                }
            } catch {
                Log-Message "error" "Error processing row: $($_.Exception.Message)"
                Log-Message "error" "Current row: $tempRow"
            }

        } # end foreach
    } # end Match-HexFiles

    <# function GetYearMonthFromFilename
     # Reads the first four characters of the first .hex file found, and stores this for use when matching the .hex filenames.
     #>
    [string] GetYearMonthFromFilename($hexFileName) {

        # Get the first .hex file in the folder. If none are found, the variable will be empty. No error is generated.
        #$firstHexFile = Get-ChildItem -Path $this._hex_file_dir -Filter '*.hex' | Sort-Object Name | Select-Object -First 1

        #if (-not $firstHexFile) {
        if (-not $hexFileName) {
            throw "No .hex files found in '$($this._hex_file_dir)'."
        }

        # Extract the first 4 characters
        #$yyMM = $firstHexFile.BaseName.Substring(0, 4)
        $yyMM = $hexFileName.BaseName.Substring(0, 4)

        # Optional: Validate the extracted yyMM format
        if ($yyMM -notmatch '^\d{4}$') {
            #throw "The filename '$($firstHexFile.Name)' does not start with a valid yyMM format."
            throw "The filename '$($hexFileName.Name)' does not start with a valid yyMM format."
        }

        # Output the result
        #Log-Message "info" "Extracted yyMM: $yyMM from file: $($firstHexFile.Name)"
        #$this._yyMM = $yyMM

        # Return the result:
        return $yyMM

    } # end GetYearMonthFromFilename

    <# function WriteHexFileMetadata
     # Writes the metadata info into the matched .hex file.
     # Returns $true for success, $false for errors.
     #>
    [bool] WriteHexFileMetadata([string] $hexFile, [hashtable] $updatedFields) {
        [bool] $retval = $false
        $psVer = $global:PSVersionTable.PSVersion.Major

        Log-Message "info" "In WriteHexFileMetadata, processing file '$($hexFile)'..."

        try {
            try {
                $hexFilePath = [System.IO.Path]::GetDirectoryName($hexFile)
                Log-Message "info" "Hex files directory = $($hexFilePath)"
                $hexFilePathNew = Join-Path -Path $hexFilePath -ChildPath "hex_files_with_metadata"

            } catch {
                Log-Message "warning" "Failed to set the new subdirectory 'hex_files_with_metadata'."
                throw $_.Exception.Message
            }

            try {
                if (Test-Path -Path $hexFilePathNew -PathType Container) {
                    Log-Message "info" "Directory '$($hexFilePathNew)' found..."
                } else {
                    $createdDir = New-Item -Path $hexFilePathNew -ItemType Directory -ErrorAction Stop

                    if ($null -ne $createdDir -and $createdDir.Exists) {
                        Log-Message "info" "Successfully created: $($createdDir.FullName)"
                    } else {
                        Log-Message "warning" "New-Item did not throw an error, but the folder does not exist."
                    }
                }
            }
            catch {
                Log-Message "error" "Error in WriteHexFileMetadata:`n$($_.Exception.Message)"
                throw "Failed to create directory: $($_.Exception.Message)"
            }

            $lines = Get-Content $hexFile
            Log-Message "info" "Retrieved $($lines.Count) lines from file $($hexFile)..."

            # Define the lines to update (these are the fields we care about)
            
            $fieldsToUpdate = @(
                "Vessel",
                "CTD#",
                "Dump#",
                "Observer",
                "Cast#",
                "Station",
                "Latitude",
                "Longitude",
                "Date GMT",
                "Time GMT",
                "Fathometer depth",
                "Cast target depth"
            )
            
            # Create updated content
            Log-Message "info" "Updating the metadata fields in file '$($hexFile)'..."

            $updatedLines = $lines | ForEach-Object {
                $line = $_
                foreach ($field in $fieldsToUpdate) {
                    if ($line -match "^\*\* $([regex]::Escape($($field)))\s*:") {
                        #Log-Message "info" "updatedFields[$($field)] = $($updatedFields[$field])"
                        $newValue = $updatedFields[$field]
                        # We need to insert Comments after 'Cast target depth'
                        if ($field -eq "Cast target depth") {
                            return "** $($field):$($newValue)", "** Comments:$($updatedFields['Comments'])"
                        } else {
                            return "** $($field):$($newValue)"
                        }
                    }
                }
                return $line
            }
            
            # The updated .hex file should be saved to a new subdirectory, so that we retain the original.
            $updatedFile = Join-Path -Path $hexFilePathNew -ChildPath ([System.IO.Path]::GetFileName($hexFile))
            Log-Message "info" "Writing updated .hex content to file '$($updatedFile)'..."

            # Don't use -Encoding UTF8, as it actually encodes as UTF-8-BOM (byte order mark)
            # This will work in multiple PS versions:
            if ($psVer -ge 7) {
                $updatedLines | Set-Content -Path $updatedFile -Encoding utf8noBOM
            } else {
                $utf8noBom = New-Object System.Text.UTF8Encoding($false)
                [System.IO.File]::WriteAllLines($updatedFile, $updatedLines, $utf8noBom)
            }

            Log-Message "info" "File $($updatedFile) successfully updated."
            $retval = $true

        } catch {
            Log-Message "error" "In WriteHexFileMetadata, external catch block: $($_.Exception.Message)"
        }

        return $retval
    }


    # ConvertLocalDateTimeToUTC
    # Does what it says, and also converts back to local time as an extra check.
    #function ConvertLocalDateTimeToUTC([string] $dateLocal, [string] $timeLocal) {
    static [bool] ConvertLocalDateTimeToUTC(
        [string] $dateLocal, 
        [string] $timeLocal,
        [ref] $dateUTC,
        [ref] $timeUTC
    ) {

        [bool]$retval = $false # return variable to indicate success/failure
        [string]$localDTcombined = ""

        try {
            # Time zone object for Alaska (handles DST automatically)
            $tz = [System.TimeZoneInfo]::FindSystemTimeZoneById("Alaskan Standard Time")
            $date_format = "yyyy/MM/dd"
            # Combine into one DateTime string and parse
            #$localDTcombined = "$((Get-Date $dateLocal).ToString("MM/dd/yyyy")) $((Get-Date $timeLocal).ToString("HH:mm"))"
            $localDTcombined = "$((Get-Date $dateLocal).ToString("yyyy/MM/dd")) $((Get-Date $timeLocal).ToString("HH:mm"))"
            Log-Message "info" "Combined local time: $($localDTCombined)."
            #$localDateTime = [datetime]::ParseExact($localDTcombined, "MM/dd/yyyy HH:mm", $null)
            $localDateTime = [datetime]::ParseExact($localDTcombined, "yyyy/MM/dd HH:mm", $null)

            # Treat as Alaska local time
            $localDateTime = [System.TimeZoneInfo]::ConvertTime($localDateTime, $tz)

            # Convert to UTC
            $utcDateTime = [System.TimeZoneInfo]::ConvertTimeToUtc($localDateTime, $tz)

            # Split into date + time variables, and store them in the reference parameters:
            #$dateUTC.Value = $utcDateTime.ToString("MM/dd/yyyy")
            $dateUTC.Value = $utcDateTime.ToString("yyyy/MM/dd")
            $timeUTC.Value = $utcDateTime.ToString("HH:mm")

            Write-Host "Local Alaska time: $dateLocal $timeLocal"
            Write-Host "Converted UTC time: $dateUTC $timeUTC"

            # --- Round-trip check: UTC → Alaska ---
            $backToLocal = [System.TimeZoneInfo]::ConvertTimeFromUtc($utcDateTime, $tz)

            $retval = $true

        } catch {
            #Log-Message "error" "Error in WriteHexFileMetadata:`n$($_.Exception.Message)"
            Log-Message "error" "Error in ConvertLocalDateTimeToUTC:`n$($_.Exception.Message)"
            $msg = "Failed to convert the date '$($dateLocal)'/ time '$($timeLocal)', combined into '$($localDTcombined)' correctly (or at all)."
            Log-Message "error" $msg
            throw $msg
        }
        Write-Host "Round-trip back to Alaska local: $($backToLocal.ToString('MM/dd/yyyy HH:mm'))"
        return $retval
    }

} # end class

# Define a return value for feedback to the calling batch file:
$result = -999
# The log lives in %LOCALAPPDATA%\write_metadata_to_hex_files\ (next to last_folders.txt). If that folder cannot
# be made or written, fall back to the temp folder so a log problem never stops a run.
$logDir = Join-Path $env:LOCALAPPDATA "write_metadata_to_hex_files"
try {
    if (-not (Test-Path -LiteralPath $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }
    Add-Content -LiteralPath (Join-Path $logDir "write_metadata_to_hex_files.log") -Value "" -Encoding UTF8 -ErrorAction Stop
} catch {
    $logDir = $env:TEMP
}
$logFile = Join-Path $logDir "write_metadata_to_hex_files.log"

# Functions to customize logging messages:
function Log-Message([string]$msgType, [string]$msg) {
    #Write-Host "In Log-Message, msgType = $msgType, msg = $msg"
    $logMsg = ""
    if ($msgType -eq "info") {
        $logMsg = "[INFO]: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $($msg)"
        Write-Host $logMsg
    } elseif ($msgType -eq "warning") {
        $logMsg = "[WARN]: $($msg)"
        Write-Warning $logMsg
    } else {
        $logMsg = "[ERROR]: $($msg)"
        Write-Error $msg
    }

    Log-To-File($logMsg)
}

function Log-To-File($msg) {
   try { Add-Content -LiteralPath $logFile -Value $msg -Encoding UTF8 -ErrorAction Stop } catch { }   # never stop a run over the log
} 

# ---- Choosing the folder and the CSV file with dialogs (used when the script gets no arguments) ----
function Get-LastFoldersFile {
    return (Join-Path $env:LOCALAPPDATA "write_metadata_to_hex_files\last_folders.txt")
}

function Read-LastFolders {
    # Returns the two folders used last time (hex folder, CSV folder); "" when unknown or gone.
    $hex = ""
    $csv = ""
    try {
        $file = Get-LastFoldersFile
        if (Test-Path -LiteralPath $file) {
            $lines = @(Get-Content -LiteralPath $file -ErrorAction Stop)
            if ($lines.Count -ge 1 -and $lines[0] -and (Test-Path -LiteralPath $lines[0])) { $hex = $lines[0] }
            if ($lines.Count -ge 2 -and $lines[1] -and (Test-Path -LiteralPath $lines[1])) { $csv = $lines[1] }
        }
    } catch { }   # a missing or unreadable file only means the dialogs start in the default place
    return @($hex, $csv)
}

function Save-LastFolders([string]$hexFolder, [string]$csvFolder) {
    try {
        $file = Get-LastFoldersFile
        $dir = Split-Path -Path $file -Parent
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
        Set-Content -LiteralPath $file -Value @($hexFolder, $csvFolder) -Encoding UTF8
    } catch { }   # not being able to remember the folders must never stop the run
}

function Select-HexFolderAndCsv {
    # Opens the two dialogs. Returns an object with .Hex and .Csv, or $null if either was cancelled.
    Add-Type -AssemblyName System.Windows.Forms
    $last = Read-LastFolders
    # First run (nothing remembered yet): start in the station form app's data folder, where File > Export CSV
    # puts files by default; if the app has not made it, start in %LOCALAPPDATA%. After the first run the
    # folders used last time win.
    $startDir = Join-Path $env:LOCALAPPDATA "oc_station_metadata_form\data"
    if (-not (Test-Path -LiteralPath $startDir -PathType Container)) { $startDir = $env:LOCALAPPDATA }
    if (-not $last[0]) { $last[0] = $startDir }
    if (-not $last[1]) { $last[1] = $startDir }
    $owner = New-Object System.Windows.Forms.Form   # invisible; keeps the dialogs in front of this window
    $owner.TopMost = $true
    $picked = $null
    try {
        # The folder is chosen with the normal Open dialog (it has an address bar, so a path can be typed
        # or pasted, and it shows the .hex files so the user can see they are in the right place).
        # The user opens the folder and clicks Open; the folder is taken from the name that comes back.
        $folderDlg = New-Object System.Windows.Forms.OpenFileDialog
        $folderDlg.Title = "Step 1 of 2: open the folder with the .hex files (you should see them listed), then click Open"
        $folderDlg.Filter = "HEX files (*.hex)|*.hex"
        $folderDlg.CheckFileExists = $false
        $folderDlg.CheckPathExists = $true
        $folderDlg.ValidateNames = $false
        $folderDlg.FileName = "Select this folder"
        if ($last[0]) { $folderDlg.InitialDirectory = $last[0] }
        if ($folderDlg.ShowDialog($owner) -ne [System.Windows.Forms.DialogResult]::OK) { return $null }
        $hexFolder = Split-Path -Path $folderDlg.FileName -Parent
        if (-not $hexFolder -or -not (Test-Path -LiteralPath $hexFolder -PathType Container)) {
            throw "The folder could not be read from the choice that was made: '$($folderDlg.FileName)'."
        }

        $fileDlg = New-Object System.Windows.Forms.OpenFileDialog
        $fileDlg.Title = "Step 2 of 2: choose the CSV file exported from the station metadata form"
        $fileDlg.Filter = "CSV files (*.csv)|*.csv|All files (*.*)|*.*"
        $fileDlg.CheckFileExists = $true
        if ($last[1]) { $fileDlg.InitialDirectory = $last[1] }
        if ($fileDlg.ShowDialog($owner) -ne [System.Windows.Forms.DialogResult]::OK) { return $null }
        $csvFile = $fileDlg.FileName

        Save-LastFolders $hexFolder (Split-Path -Path $csvFile -Parent)
        $picked = [pscustomobject]@{ Hex = $hexFolder; Csv = $csvFile }
    } finally {
        $owner.Dispose()
    }
    return $picked
}

Log-Message "info" "Starting the 'write_metadata_to_hex_files.ps1' script..."
Write-Host "Log file: $logFile"

$metadata = $null

try {
    $hexDirArg = $null
    $csvArg = $null
    if ($args.Count -eq 2) {
        $hexDirArg = $args[0]
        $csvArg = $args[1]
    } elseif ($args.Count -eq 0) {
        Write-Host "A window will open to choose the folder with the .hex files, then one to choose the CSV file."
        $picked = Select-HexFolderAndCsv
        if ($null -eq $picked) {
            $result = -4
            throw "Nothing was chosen, so nothing was done."
        }
        $hexDirArg = $picked.Hex
        $csvArg = $picked.Csv
        Write-Host ""
        Write-Host "Ready to run:"
        Write-Host "  .hex files folder : $hexDirArg"
        Write-Host "  CSV file          : $csvArg"
        Write-Host "  Updated copies go to the 'hex_files_with_metadata' folder inside the .hex files folder."
        Write-Host ""
        [void](Read-Host "Press Enter to run, or close this window to cancel")
    } else {
        $result = -3
        throw "ERROR! Run it with no arguments to choose the files in dialogs, or pass in the .HEX files directory and the full path and filename of the metadata CSV file."
    }

    Log-Message "info" "args:"
    Log-Message "info" ".HEX files directory: $($hexDirArg)"
    Log-Message "info" "Metadata CSV: $($csvArg)"

    $metadata = [HexFileMetadata]::new($hexDirArg, $csvArg)
    #$metadata.GetYearMonthFromFilename()
    $metadata.LoadCsvData()
    $metadata.MatchHexFiles()
    Log-Message "info" "Hex files count: $($metadata._merged_data.Count)"
    Log-Message "info" "Matched files: $($metadata._matched_recs_count)"
    Log-Message "info" "Unmatched Files: $($metadata._unmatched_recs_count)"
    Log-Message "info" "Failed to write: $($metadata._failed_recs_count)"
    if ($metadata._failed_recs_count -gt 0) {
        $result = -2
    } else {
        $result = 0
    }
} catch {
    Log-Message "error" $_.Exception.Message
    if ($result -ne -3 -and $result -ne -4) { $result = -1 }   # keep -3 (wrong arguments) and -4 (cancelled) if already set
} finally {
    Log-Message "info" "Program completed with code $result (0 indicates success)."
    Log-Message "info" "==========================================================`n"
}

# Return the result to the caller (a batch file can read it from %ERRORLEVEL%):
exit $result

