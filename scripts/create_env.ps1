# 历史 5 环境方案（Windows 备用）；WSL/Linux 的 2 环境推荐方案见
# docs/env-matrix.md 与 scripts/create_env_2.sh
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent

function New-ModelEnv($name, $reqPath, [bool]$withTorch) {
  Write-Host "=== 创建环境 $name ==="
  conda create -n $name python=3.11 -y
  if ($withTorch) {
    conda run -n $name python -m pip install torch==2.5.1 torchvision==0.20.1 --index-url https://download.pytorch.org/whl/cu121
  }
  conda run -n $name python -m pip install -r $reqPath
  Write-Host "=== $name 完成 ==="
}

New-ModelEnv "cw-wd14"       "$root/models/wd14-vit-tagger-v3/env.lock/requirements.txt"  $false
New-ModelEnv "cw-florence2"  "$root/models/florence-2-large/env.lock/requirements.txt"    $true
New-ModelEnv "cw-qwen25vl-awq" "$root/models/qwen25-vl-3b-awq/env.lock/requirements.txt"  $true
New-ModelEnv "cw-joycaption-nf4"  "$root/models/joycaption-alpha-two-nf4/env.lock/requirements.txt"  $true
New-ModelEnv "cw-qwen25vl-fp16"   "$root/models/qwen25-vl-3b-fp16/env.lock/requirements.txt"         $true
Write-Host "全部模型环境已创建。"
