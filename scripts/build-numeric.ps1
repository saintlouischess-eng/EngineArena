param([string]$Compiler,[switch]$Required)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$source = Join-Path $root 'native\arena_numeric.c'
$target = Join-Path $root 'build\numeric'
New-Item -ItemType Directory -Path $target -Force | Out-Null
$dll = Join-Path $target 'ArenaNumeric.dll'
if (-not $Compiler) {
    $gcc = Get-Command gcc.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($gcc) { $Compiler = $gcc.Source }
    elseif (Test-Path -LiteralPath 'C:\msys64\ucrt64\bin\gcc.exe') { $Compiler = 'C:\msys64\ucrt64\bin\gcc.exe' }
}
if (-not $Compiler) {
    if ($Required) { throw 'A 64-bit GCC compiler is required for the optional rating accelerator.' }
    Write-Warning 'No GCC selected. Using the built-in Python rating solver.'
    return
}
$Compiler = (Get-Item -LiteralPath $Compiler).FullName
$prior = $env:PATH
try {
    $env:PATH = (Split-Path -Parent $Compiler) + ';' + $env:PATH
    $machine = & $Compiler -dumpmachine
    if ($LASTEXITCODE -ne 0 -or $machine -notlike 'x86_64*mingw*') { throw 'Expected x64 MinGW-w64 GCC.' }
    # MinGW derives a DLL's preferred base from its output path. Set a stable
    # hint for byte-identical builds on the same toolchain. Keep ASLR enabled.
    & $Compiler -std=c11 -O3 -fno-fast-math -ffp-contract=off -Wall -Wextra -Werror -shared -static-libgcc '-Wl,--no-insert-timestamp,--image-base,0x286b60000,--dynamicbase' $source -o $dll
    if ($LASTEXITCODE -ne 0) { throw 'Numerical kernel build failed.' }
    Write-Output $dll
}
finally { $env:PATH = $prior }
