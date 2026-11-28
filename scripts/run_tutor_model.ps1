<#
.SYNOPSIS
  Chạy server model của AI Tutor (llama.cpp) chỉ trên 127.0.0.1.

.DESCRIPTION
  Một server phục vụ cả Base và adapter: backend bật/tắt LoRA theo từng request.
  API key lấy từ biến môi trường TUTOR_LLM_API_KEY (cùng giá trị với services/api/.env)
  và truyền cho llama.cpp qua biến môi trường, không đặt trên dòng lệnh.

.EXAMPLE
  $env:TUTOR_LLM_API_KEY = "<chuỗi ngẫu nhiên giống trong services/api/.env>"
  powershell -ExecutionPolicy Bypass -File scripts\run_tutor_model.ps1
#>
param(
  [string]$Root = "D:\AIStudy_Artifacts",
  [string]$LlamaDir = "",
  [string]$Model = "",
  [string]$Lora = "",
  [int]$Port = 8085,
  [int]$Context = 3072,
  [int]$GpuLayers = 99
)
$ErrorActionPreference = "Stop"

if (-not $LlamaDir) { $LlamaDir = Join-Path $Root "tools\llama.cpp" }
if (-not $Model) { $Model = Join-Path $Root "models\gguf\Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf" }
if (-not $Lora) { $Lora = Join-Path $Root "models\gguf\qwen-vi-full-lora-f16.gguf" }
$Server = Join-Path $LlamaDir "llama-server.exe"

if (-not $env:TUTOR_LLM_API_KEY -or $env:TUTOR_LLM_API_KEY.Length -lt 24) {
  throw "Đặt TUTOR_LLM_API_KEY (ít nhất 24 ký tự, giống giá trị trong services/api/.env) trước khi chạy."
}
foreach ($Path in @($Server, $Model, $Lora)) {
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Không tìm thấy tệp: $Path" }
}
if ($Port -lt 1024 -or $Port -gt 65535) { throw "Port phải trong khoảng 1024-65535." }

# llama.cpp (b12833) đọc API key từ LLAMA_API_KEY; không đặt trên dòng lệnh để tránh lộ trong danh sách tiến trình.
$env:LLAMA_API_KEY = $env:TUTOR_LLM_API_KEY
Write-Host "Model : $Model"
Write-Host "LoRA  : $Lora"
Write-Host "Server: http://127.0.0.1:$Port  (Ctrl+C để dừng)"
& $Server `
  --model $Model `
  --lora $Lora `
  --host 127.0.0.1 `
  --port $Port `
  --ctx-size $Context `
  --n-gpu-layers $GpuLayers `
  --parallel 1 `
  --jinja
