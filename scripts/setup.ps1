param([switch]$SkipWeights)
$ErrorActionPreference = "Continue"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

Write-Host "=== 1/5 安装自检 ==="
python scripts/install_check.py
Write-Host "=== 2/5 服务依赖（需在 cw-server/目标解释器下）==="
pip install -e "./server[dev]"
Write-Host "=== 3/5 模型环境 ==="
powershell -ExecutionPolicy Bypass -File scripts/create_env.ps1
if (-not $SkipWeights) {
  Write-Host "=== 4/5 模型权重（约 30GB；可 Ctrl+C 后用 --only 分次）==="
  conda run -n cw-wd14 python scripts/download_models.py
}
Write-Host "=== 5/5 前端依赖 ==="   # F76：不再随 SkipWeights 一起跳过
Push-Location web
npm install
Pop-Location
Write-Host "完成。启动：server> uvicorn app.main:app --port 8321  |  web> npm run dev"
