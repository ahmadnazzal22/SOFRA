param($Port=3101)
Write-Host "Starting backend on port 8002..."
Write-Host "Starting frontend on port $Port..."
Write-Host "Press Ctrl+C to stop servers and exit."
Start-Process python -ArgumentList "run_backend.py" -NoNewWindow -Wait &
Start-Sleep 3
Write-Host "Frontend starting..."
Start-Process cmd -ArgumentList "/c", "set SOFRA_E2E_PORT=" + $Port + " && npx next start -p " + $Port -NoNewWindow -Wait &
Start-Sleep 5
Write-Host "Servers should be running now."