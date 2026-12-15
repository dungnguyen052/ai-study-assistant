<#
.SYNOPSIS
  Chạy cả dự án bằng một lệnh: tự cài đặt lần đầu, PostgreSQL, model Qwen (nếu có trên máy), API và app Web.

.DESCRIPTION
  Lần đầu (máy mới clone repo), script tự:
    - kiểm tra Node.js 22.13+, Python 3.12, Docker Desktop;
    - tạo services/api/.venv và cài thư viện Python (cài lại khi requirements thay đổi);
    - tạo services/api/.env từ .env.example với JWT_SECRET và khóa nội bộ Tutor ngẫu nhiên;
    - tạo apps/student-app/.env và cài thư viện npm.
  Người dùng chỉ cần dán GEMINI_API_KEY vào services/api/.env để bật đọc ảnh.

  Gia sư AI (Qwen) tự bật khi tìm thấy model trong C:\AIStudy_Artifacts hoặc D:\AIStudy_Artifacts
  (hoặc -ArtifactsRoot), trừ khi .env đặt TUTOR_ENABLED=false. Model không nằm trong Git.

  Model và API mở trong hai cửa sổ PowerShell thu nhỏ; Expo Web chạy trong terminal hiện tại.
  Khóa trong .env chỉ được truyền qua biến môi trường của tiến trình con, không in ra màn hình.

.EXAMPLE
  npm run dev           # bật tất cả
  npm run dev -- -NoWeb # chỉ bật phần nền (database, model, API)
  npm run dev:status    # xem cái nào đang chạy
  npm run dev:stop      # dừng model, API và database
#>
param(
  [switch]$Stop,
  [switch]$Status,
  [switch]$NoModel,
  [switch]$NoWeb,
  [string]$ArtifactsRoot = "",
  [string]$Lora = ""
)
# Continue: lệnh native (docker, npm, pip) ghi ra stderr không làm dừng script; lỗi được kiểm tra bằng $LASTEXITCODE.
$ErrorActionPreference = "Continue"
$Repo = Split-Path -Parent $PSScriptRoot
$Api = Join-Path $Repo "services\api"
$EnvFile = Join-Path $Api ".env"
$Python = Join-Path $Api ".venv\Scripts\python.exe"
$Compose = Join-Path $Repo "infrastructure\docker-compose.yml"
$ApiPort = 8000
$ModelPort = 8085

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }
function Write-Ok([string]$Text) { Write-Host "    $Text" -ForegroundColor Green }
function Write-Warn([string]$Text) { Write-Host "    $Text" -ForegroundColor Yellow }
function Stop-With([string]$Text) { Write-Host "`nLỖI: $Text" -ForegroundColor Red; exit 1 }

function Test-Port([int]$Port) {
  $client = New-Object Net.Sockets.TcpClient
  try { $client.ConnectAsync("127.0.0.1", $Port).Wait(400) -and $client.Connected } catch { $false } finally { $client.Dispose() }
}

function Wait-Port([int]$Port, [int]$Seconds) {
  $deadline = (Get-Date).AddSeconds($Seconds)
  while ((Get-Date) -lt $deadline) {
    if (Test-Port $Port) { return $true }
    Start-Sleep -Milliseconds 700
  }
  return $false
}

function New-Secret([int]$Bytes) {
  $buffer = New-Object byte[] $Bytes
  $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
  try { $rng.GetBytes($buffer) } finally { $rng.Dispose() }
  return ([Convert]::ToBase64String($buffer) -replace '[+/=]', '')
}

# Đọc / ghi một biến trong services/api/.env mà không in giá trị.
function Get-EnvValue([string]$Name) {
  if (-not (Test-Path $EnvFile)) { return "" }
  $line = Get-Content $EnvFile -Encoding UTF8 | Where-Object { $_ -match "^\s*$Name\s*=" } | Select-Object -Last 1
  if (-not $line) { return "" }
  return ($line -split "=", 2)[1].Trim().Trim('"').Trim("'")
}

function Set-EnvValue([string]$Name, [string]$Value) {
  $lines = @(Get-Content $EnvFile -Encoding UTF8)
  $found = $false
  $lines = $lines | ForEach-Object { if ($_ -match "^\s*$Name\s*=") { $found = $true; "$Name=$Value" } else { $_ } }
  if (-not $found) { $lines += "$Name=$Value" }
  [IO.File]::WriteAllLines($EnvFile, [string[]]$lines, (New-Object Text.UTF8Encoding($false)))
}

function Get-Health {
  try { Invoke-RestMethod "http://127.0.0.1:$ApiPort/api/v1/health" -TimeoutSec 3 } catch { $null }
}

# Dừng tiến trình đang nghe một cổng, kèm cửa sổ PowerShell mà script này đã mở cho nó.
function Stop-PortOwner([int]$Port, [string]$Label) {
  $owners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique
  if (-not $owners) { Write-Ok "$Label không chạy."; return }
  $all = Get-CimInstance Win32_Process
  foreach ($owner in $owners) {
    $target = $owner
    $current = $all | Where-Object ProcessId -eq $owner
    while ($current) {
      $parent = $all | Where-Object ProcessId -eq $current.ParentProcessId
      if (-not $parent) { break }
      if ($parent.Name -eq "powershell.exe" -and $parent.CommandLine -match "run_tutor_model\.ps1|uvicorn app\.main") { $target = $parent.ProcessId; break }
      $current = $parent
    }
    & taskkill /PID $target /T /F *> $null
  }
  Write-Ok "Đã dừng $Label."
}

# Cổng database lấy từ DATABASE_URL (chỉ đọc số cổng). Mặc định 15432 là PostgreSQL trong docker-compose.yml.
function Get-DbPort {
  if ((Get-EnvValue "DATABASE_URL") -match '@[^/@]+:(\d+)/') { return [int]$Matches[1] }
  return 15432
}

function Show-Status {
  $dbPort = Get-DbPort
  Write-Host ("Database ($dbPort) : " + $(if (Test-Port $dbPort) { "đang chạy" } else { "tắt" }))
  Write-Host ("Model Qwen (8085): " + $(if (Test-Port $ModelPort) { "đang chạy" } else { "tắt" }))
  $health = Get-Health
  if ($health) {
    Write-Host "API (8000)       : đang chạy"
    Write-Host ("  Gia sư AI      : " + $(if ($health.ai_enabled) { "bật" } else { "tắt" }))
    Write-Host ("  Đọc ảnh Gemini : " + $(if ($health.vision_enabled) { "bật" } else { "tắt" }))
  } else {
    Write-Host "API (8000)       : tắt"
  }
  Write-Host ("Web (8081)       : " + $(if (Test-Port 8081) { "đang chạy" } else { "tắt" }))
}

if ($Status) { Show-Status; exit 0 }

if ($Stop) {
  Write-Step "Dừng dự án"
  Stop-PortOwner $ApiPort "API"
  Stop-PortOwner $ModelPort "model Qwen"
  docker compose -f $Compose stop *> $null
  Write-Ok "Đã dừng database (dữ liệu vẫn giữ nguyên)."
  exit 0
}

# 0. Công cụ cần có
Write-Step "Kiểm tra công cụ"
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Stop-With "Chưa cài Node.js 22.13+ (https://nodejs.org)." }
$nodeVersion = [version]((node -v).TrimStart("v"))
if ($nodeVersion -lt [version]"22.13.0") { Stop-With "Cần Node.js 22.13+, máy đang có $nodeVersion." }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Stop-With "Chưa cài Docker Desktop (https://www.docker.com/products/docker-desktop)." }
Write-Ok "Node.js $nodeVersion, Docker có sẵn."

# 1. Python và thư viện API
Write-Step "Môi trường Python"
if (-not (Test-Path $Python)) {
  $py = $null
  if (Get-Command py -ErrorAction SilentlyContinue) { py -3.12 -c "pass" *> $null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-3.12") } }
  if (-not $py -and (Get-Command python -ErrorAction SilentlyContinue)) {
    $ver = python -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($ver -eq "3.12") { $py = @("python") }
  }
  if (-not $py) { Stop-With "Chưa cài Python 3.12 (https://www.python.org/downloads/, tick 'Add python.exe to PATH')." }
  Write-Ok "Tạo services\api\.venv…"
  $pyArgs = @($py | Select-Object -Skip 1) + @("-m", "venv", (Join-Path $Api ".venv"))
  & $py[0] @pyArgs
  if (-not (Test-Path $Python)) { Stop-With "Không tạo được services\api\.venv." }
}
$requirements = @("requirements.txt", "requirements-dev.txt") | ForEach-Object { Join-Path $Api $_ }
$stampFile = Join-Path $Api ".venv\.requirements.sha256"
$stamp = ($requirements | ForEach-Object { (Get-FileHash $_ -Algorithm SHA256).Hash }) -join ""
if (-not (Test-Path $stampFile) -or (Get-Content $stampFile -Raw).Trim() -ne $stamp) {
  Write-Ok "Cài thư viện Python (lần đầu mất vài phút)…"
  & $Python -m pip install --disable-pip-version-check -q -r (Join-Path $Api "requirements-dev.txt")
  if ($LASTEXITCODE -ne 0) { Stop-With "pip install lỗi. Xem thông báo ở trên." }
  Set-Content $stampFile $stamp -NoNewline
}
Write-Ok "Sẵn sàng."

# 2. Tệp cấu hình
Write-Step "Cấu hình"
if (-not (Test-Path $EnvFile)) {
  Copy-Item (Join-Path $Api ".env.example") $EnvFile
  Write-Ok "Đã tạo services\api\.env từ .env.example."
}
if ((Get-EnvValue "JWT_SECRET").Length -lt 32 -or (Get-EnvValue "JWT_SECRET") -like "CHANGE_ME*") {
  Set-EnvValue "JWT_SECRET" (New-Secret 48)
  Write-Ok "Đã tạo JWT_SECRET ngẫu nhiên."
}
if ((Get-EnvValue "TUTOR_LLM_API_KEY").Length -lt 24) {
  Set-EnvValue "TUTOR_LLM_API_KEY" (New-Secret 32)
  Write-Ok "Đã tạo khóa nội bộ cho model Qwen."
}
$appEnv = Join-Path $Repo "apps\student-app\.env"
if (-not (Test-Path $appEnv)) { Copy-Item (Join-Path $Repo "apps\student-app\.env.example") $appEnv; Write-Ok "Đã tạo apps\student-app\.env." }
$geminiKey = Get-EnvValue "GEMINI_API_KEY"
$visionSetting = (Get-EnvValue "VISION_ENABLED").ToLower()
if (-not $geminiKey) { Write-Warn "Chưa có GEMINI_API_KEY trong services\api\.env: đọc ảnh sẽ tắt. Dán khóa vào dòng GEMINI_API_KEY= rồi chạy lại." }
elseif ($visionSetting -eq "false") { Write-Warn "VISION_ENABLED=false trong .env: đọc ảnh đang tắt." }
else { Write-Ok "Đã có GEMINI_API_KEY." }
$geminiKey = $null

# 3. Docker và database
Write-Step "Database"
docker info *> $null
if ($LASTEXITCODE -ne 0) {
  $desktop = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
  if (-not (Test-Path $desktop)) { Stop-With "Docker chưa chạy. Mở Docker Desktop rồi chạy lại." }
  Write-Warn "Docker chưa chạy, đang mở Docker Desktop (có thể mất 1-2 phút)…"
  Start-Process $desktop
  $deadline = (Get-Date).AddSeconds(180)
  do { Start-Sleep 3; docker info *> $null } while ($LASTEXITCODE -ne 0 -and (Get-Date) -lt $deadline)
  if ($LASTEXITCODE -ne 0) { Stop-With "Docker chưa sẵn sàng sau 3 phút. Mở Docker Desktop, đợi 'Engine running' rồi chạy lại." }
}
$dbPort = Get-DbPort
if ($dbPort -eq 15432) {
  docker compose -f $Compose up -d --wait *> $null
  if ($LASTEXITCODE -ne 0) { Stop-With "Không bật được PostgreSQL. Chạy 'docker compose -f infrastructure/docker-compose.yml up -d' để xem lỗi (cổng 15432 có bị chiếm không?)." }
} elseif (-not (Test-Port $dbPort)) {
  # DATABASE_URL trỏ tới database khác: bật container Docker đang publish cổng đó, nếu có.
  $container = docker ps -a --filter "publish=$dbPort" --format "{{.Names}}" 2>$null | Select-Object -First 1
  if (-not $container) { Stop-With "DATABASE_URL trỏ tới cổng $dbPort nhưng chưa có database nào chạy ở đó. Bật database đó, hoặc dùng cổng 15432 như .env.example." }
  docker start $container *> $null
  if (-not (Wait-Port $dbPort 60)) { Stop-With "Container $container chưa mở cổng $dbPort sau 60 giây." }
  Start-Sleep 2
}
Write-Ok "PostgreSQL sẵn sàng ở 127.0.0.1:$dbPort."

# 4. Model Qwen: tự bật khi có model trên máy, trừ khi .env đặt TUTOR_ENABLED=false.
$tutorSetting = (Get-EnvValue "TUTOR_ENABLED").ToLower()
$tutorOn = $false
$selection = ""
if (-not $ArtifactsRoot) {
  $ArtifactsRoot = @("C:\AIStudy_Artifacts", "D:\AIStudy_Artifacts") |
    Where-Object { Test-Path (Join-Path $_ "tools\llama.cpp\llama-server.exe") } | Select-Object -First 1
}
$modelReady = $ArtifactsRoot -and (Test-Path (Join-Path $ArtifactsRoot "tools\llama.cpp\llama-server.exe")) -and
  (Test-Path (Join-Path $ArtifactsRoot "models\gguf\Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf"))
if ($NoModel -or $tutorSetting -match "^(false|0|no)$") {
  Write-Step "Model Qwen: tắt (-NoModel hoặc TUTOR_ENABLED=false)"
} elseif (-not $modelReady) {
  Write-Step "Model Qwen: không tìm thấy trên máy, Gia sư AI tắt"
  Write-Warn "Cần thư mục AIStudy_Artifacts (llama.cpp + model, không có trong Git) ở C:\ hoặc D:\, hoặc chạy với -ArtifactsRoot <thư mục>."
} else {
  $tutorOn = $true
  $configured = Get-EnvValue "TUTOR_SELECTION_PATH"
  $defaultSelection = Join-Path $ArtifactsRoot "models\tutor-selection.json"
  if (-not $configured -and (Test-Path $defaultSelection)) { $selection = $defaultSelection }
  Write-Step "Model Qwen"
  if (Test-Port $ModelPort) {
    Write-Ok "Đã chạy sẵn ở cổng $ModelPort."
  } else {
    $modelArgs = @("-NoExit", "-ExecutionPolicy", "Bypass", "-File", "`"$(Join-Path $PSScriptRoot 'run_tutor_model.ps1')`"", "-Root", "`"$ArtifactsRoot`"")
    if ($Lora) { $modelArgs += @("-Lora", "`"$Lora`"") }
    # Khóa chỉ đi qua biến môi trường của cửa sổ model (không nằm trên dòng lệnh), rồi xóa khỏi terminal này.
    $env:TUTOR_LLM_API_KEY = Get-EnvValue "TUTOR_LLM_API_KEY"
    Start-Process powershell -WindowStyle Minimized -ArgumentList $modelArgs
    Remove-Item Env:TUTOR_LLM_API_KEY
    Write-Ok "Đang nạp model từ $ArtifactsRoot (cửa sổ PowerShell thu nhỏ)…"
  }
}

# 5. API
Write-Step "API"
$health = Get-Health
if ($health) {
  Write-Ok "Đã chạy sẵn ở cổng $ApiPort. Nếu vừa sửa .env, chạy npm run dev:stop rồi npm run dev."
} else {
  Push-Location $Api
  & $Python -m alembic upgrade head *> $null
  $migrated = $LASTEXITCODE -eq 0
  Pop-Location
  if (-not $migrated) {
    Stop-With ("Migration lỗi. Chạy 'cd services\api; .\.venv\Scripts\python.exe -m alembic upgrade head' để xem chi tiết.`n" +
      "Nếu báo 'Can't locate revision', database đang chứa dữ liệu của nhánh khác. Với database mặc định (15432), " +
      "xóa và tạo lại bằng: docker compose -f infrastructure/docker-compose.yml down -v (MẤT dữ liệu trong database đó).")
  }
  # Biến môi trường ghi đè .env chỉ cho cửa sổ API này.
  $env:TUTOR_ENABLED = $(if ($tutorOn) { "true" } else { "false" })
  if ($selection) { $env:TUTOR_SELECTION_PATH = $selection }
  Start-Process powershell -WindowStyle Minimized -WorkingDirectory $Api -ArgumentList "-NoExit -ExecutionPolicy Bypass -Command `"`$Host.UI.RawUI.WindowTitle='AI Study - API'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port $ApiPort`""
  Remove-Item Env:TUTOR_ENABLED
  if ($selection) { Remove-Item Env:TUTOR_SELECTION_PATH }
  if (-not (Wait-Port $ApiPort 60)) { Stop-With "API chưa lên sau 60 giây. Mở cửa sổ 'AI Study - API' trên taskbar để xem lỗi." }
  Write-Ok "API chạy ở http://localhost:$ApiPort/docs"
}

if ($tutorOn) {
  Write-Host "    Chờ model Qwen nạp xong…" -NoNewline
  if (Wait-Port $ModelPort 180) { Write-Host " xong." -ForegroundColor Green }
  else { Write-Host ""; Write-Warn "Model chưa lên sau 3 phút. Mở cửa sổ PowerShell chạy run_tutor_model.ps1 để xem lỗi." }
}

Write-Step "Trạng thái"
Show-Status

# 6. Web
if ($NoWeb) { Write-Host "`nDừng tất cả: npm run dev:stop"; exit 0 }
Write-Step "Web"
Set-Location $Repo
$installed = Join-Path $Repo "node_modules\.package-lock.json"
if (-not (Test-Path $installed) -or (Get-Item (Join-Path $Repo "package-lock.json")).LastWriteTime -gt (Get-Item $installed).LastWriteTime) {
  Write-Ok "Cài thư viện npm (lần đầu mất vài phút)…"
  npm install --no-audit --no-fund
  if ($LASTEXITCODE -ne 0) { Stop-With "npm install lỗi. Xem thông báo ở trên." }
}
Write-Ok "Mở http://localhost:8081. Ctrl+C để dừng Web; dừng tất cả: npm run dev:stop"
npm run web
