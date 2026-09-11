$ErrorActionPreference = "SilentlyContinue"

Write-Host "1. Launching Nova.exe..."
$proc = Start-Process -FilePath "C:\Users\gaura\AppData\Local\Programs\frontend\Nova.exe" -PassThru
Start-Sleep -Seconds 4

Write-Host "`n2. Active Nova processes:"
Get-Process -Name 'Nova', 'nova_core' | Select-Object Id, ProcessName, MainWindowHandle | Format-Table -AutoSize

Write-Host "`n3. Closing main window..."
Get-Process -Name 'Nova' | Where-Object { $_.MainWindowHandle -ne 0 } | ForEach-Object {
    Write-Host "Sending CloseMainWindow to PID $($_.Id)..."
    $_.CloseMainWindow()
}

Start-Sleep -Seconds 3

Write-Host "`n4. Remaining processes after close:"
$rem = Get-Process -Name 'Nova', 'nova_core'
if ($rem) {
    $rem | Select-Object Id, ProcessName | Format-Table -AutoSize
    Write-Host "FAIL: Processes still running!"
    exit 1
} else {
    Write-Host "SUCCESS: Zero Nova processes running! Clean shutdown verified."
    exit 0
}
