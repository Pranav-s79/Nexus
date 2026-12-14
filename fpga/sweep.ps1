param(
    [Parameter(Mandatory = $true)]
    [string] $Vivado,
    [ValidateSet('synth', 'route')]
    [string] $Phase = 'route',
    [ValidateSet('dynamic', 'first_fit', 'scalar', 'fixed8', 'fixed16', 'fixed24')]
    [string[]] $Configurations = @('dynamic', 'first_fit', 'scalar', 'fixed8', 'fixed16', 'fixed24')
)

$ErrorActionPreference = 'Stop'
$vivadoPath = (Get-Command $Vivado -CommandType Application).Source
$flow = Join-Path $PSScriptRoot 'implement_backend.tcl'
$build = Join-Path $PSScriptRoot 'build'
$parameters = @{
    dynamic = @(0, 2)
    first_fit = @(1, 2)
    scalar = @(2, 2)
    fixed8 = @(3, 1)
    fixed16 = @(3, 2)
    fixed24 = @(3, 3)
}

$failures = @()
foreach ($configuration in $Configurations) {
    $mode, $fixedSlices = $parameters[$configuration]
    $destination = Join-Path (Join-Path $build $configuration) $Phase
    New-Item -ItemType Directory -Force -Path $destination | Out-Null
    Push-Location $destination
    try {
        $arguments = @('-mode', 'batch', '-nojournal', '-log', "${Phase}.log", '-source', $flow,
                       '-tclargs', '.', $mode, $fixedSlices, $Phase)
        & $vivadoPath @arguments
        if ($LASTEXITCODE -ne 0) {
            $failures += "$configuration (exit $LASTEXITCODE)"
            Write-Warning "Vivado $Phase failed for $configuration. See $destination."
        }
    } finally {
        Pop-Location
    }
}
if ($failures.Count -gt 0) {
    throw "Vivado $Phase failed for $($failures -join ', ')."
}
