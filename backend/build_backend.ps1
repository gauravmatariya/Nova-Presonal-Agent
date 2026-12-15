param([switch]$CpuOnly)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$ship = Join-Path $root "scratch\ship"
$env:TEMP = (New-Item -ItemType Directory -Force (Join-Path $ship "tmp")).FullName
$env:TMP = $env:TEMP
$env:PYINSTALLER_CONFIG_DIR = $env:TEMP
$env:PYTHONUTF8 = '1'
$python = "$PSScriptRoot\venv\Scripts\python.exe"
# Optional build overlay. Keep the CPU runtime in the developer venv intact.
# From repo root: backend\venv\Scripts\python.exe -m pip install --only-binary=:all: --no-deps --target scratch/ship/dml onnxruntime-directml==1.24.4
$priorPath = $env:PYTHONPATH
$priorDml = $env:NOVA_BUILD_DML
try {
    $env:NOVA_BUILD_DML = $null
    if (!$CpuOnly -and (Test-Path -LiteralPath "$ship\dml\onnxruntime")) {
        $env:NOVA_BUILD_DML = "$ship\dml"
        $env:PYTHONPATH = $env:NOVA_BUILD_DML
        & $python -c "import onnxruntime as o; assert o.__version__=='1.24.4' and {'DmlExecutionProvider','CPUExecutionProvider'}.issubset(o.get_available_providers())"
        if ($LASTEXITCODE) { throw "Invalid DirectML overlay. Repair it or pass -CpuOnly." }
        Write-Host "Packaging ONNX DirectML with CPU fallback"
    } else {
        Write-Host "Packaging standard venv ONNX runtime"
    }
    & $python -m PyInstaller --noconfirm --distpath "$ship\dist" --workpath "$ship\work" "$PSScriptRoot\nova_core.spec"
    if ($LASTEXITCODE) { throw "PyInstaller failed" }
} finally {
    $env:PYTHONPATH = $priorPath
    $env:NOVA_BUILD_DML = $priorDml
}
