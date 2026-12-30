$ErrorActionPreference = "Stop"
$dirs = @(
  "server/app/core","server/app/db/migrations","server/app/api","server/app/scheduler",
  "server/app/workers","server/app/services","server/app/schemas","server/tests",
  "web/src/api","web/src/stores","web/src/router","web/src/views",
  "web/src/components/SchemaForm","web/src/theme",
  "models","data","docs/adr","scripts"
)
foreach ($d in $dirs) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
$pkgs = @("server/app","server/app/core","server/app/db","server/app/api",
          "server/app/scheduler","server/app/workers","server/app/services",
          "server/app/schemas","server/tests")
foreach ($p in $pkgs) { New-Item -ItemType File -Force -Path (Join-Path $p "__init__.py") | Out-Null }
if (-not (Test-Path ".git")) { git init }
Write-Host "Sprint1-D1: repo skeleton ready."
