# dde_poc.py self-test without XQ: hidden Excel acts as the DDE server (service Excel, topic T).
# Covers request, advise updates, and reconnect after the server closes and reopens.
# Run: powershell -ExecutionPolicy Bypass -File selftest_excel.ps1
$ErrorActionPreference = "Stop"
$d = $PSScriptRoot
$csv = Join-Path $d "_selftest.csv"

function New-Server($v) {
  $x = New-Object -ComObject Excel.Application; $x.DisplayAlerts = $false
  $s = $x.Workbooks.Add().Worksheets.Item(1); $s.Name = "T"; $s.Range("A1").Value2 = $v
  return @{ App = $x; Sheet = $s }
}
function Stop-Server($srv) { $srv.App.Workbooks.Item(1).Close($false); $srv.App.Quit() }

$a = New-Server 100
$b = $null
try {
  $req = & python -I "$d\dde_poc.py" --service Excel --topic T --request R1C1
  if (-not ($req -match "R1C1 = '100'")) { throw "request failed: $req" }

  $p = Start-Process python -ArgumentList "-I", "$d\dde_poc.py", "--service", "Excel", "--topic", "T", "--duration", "20", "--out", $csv, "R1C1" -NoNewWindow -PassThru
  Start-Sleep 2; $a.Sheet.Range("A1").Value2 = 11; Start-Sleep 1
  Stop-Server $a; $a = $null
  Start-Sleep 4
  $b = New-Server 2
  Start-Sleep 8; $b.Sheet.Range("A1").Value2 = 22; Start-Sleep 1; $b.Sheet.Range("A1").Value2 = 23
  $p.WaitForExit()

  $vals = (Import-Csv $csv).value -join ","
  if ($vals -ne "11,22,23") { throw "advise/reconnect failed, got: $vals" }
  "PASS (request, advise, reconnect)"
} finally {
  if ($a) { Stop-Server $a }
  if ($b) { Stop-Server $b }
  Remove-Item $csv -ErrorAction SilentlyContinue
}
