param(
    [ValidateSet('verify', 'corpus', 'chunks', 'external', 'singhal')]
    [string]$Stage = 'verify'
)
$ErrorActionPreference = 'Stop'
$publicationBase = $PSScriptRoot
$workspace = Split-Path -Parent $publicationBase
$frozen = Join-Path $publicationBase 'frozen_code'
$python = Join-Path $workspace '.venv/Scripts/python.exe'
$runDirectory = Join-Path $publicationBase 'calculations'
Set-Location -LiteralPath $workspace

# A fresh process gets exactly the documented profile, not ambient ablations.
Get-ChildItem Env: | Where-Object { $_.Name -match '^RULE_(EXTRACTOR|RISK)_' } |
    ForEach-Object { Remove-Item -LiteralPath ('Env:' + $_.Name) }
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:KIMI_HF_CACHE = 'C:\Users\User\hf_cache_kimi_20261130'
$env:OMP_NUM_THREADS = '2'
$env:MKL_NUM_THREADS = '2'
$env:PUBLICATION_DATA_ROOT = $workspace
$env:PUBLICATION_RUN_DIR = $runDirectory
$env:RULE_EXTRACTOR_SQLITE_PATH = Join-Path $runDirectory 'sandbox/rules.sqlite'
$env:RULE_EXTRACTOR_OUTPUT_DIR = Join-Path $runDirectory 'sandbox/output'
$env:RULE_EXTRACTOR_ENABLE_SOFT = '0'
$env:RULE_EXTRACTOR_GENRE_TRIGGERS = '0'
$env:RULE_EXTRACTOR_KEEP_DUPLICATES = '0'
$env:RULE_EXTRACTOR_EMIT_UNRESOLVED_COND = '0'
$env:RULE_EXTRACTOR_EMIT_HINT_FALLBACK = '0'
$env:RULE_EXTRACTOR_GPU = '1'

& $python -B -X utf8 (Join-Path $frozen 'verify_frozen.py') --inputs
if ($LASTEXITCODE -ne 0) { throw 'Frozen source or input verification failed' }
& $python -B -X utf8 (Join-Path $publicationBase 'work/verify_runtime.py')
if ($LASTEXITCODE -ne 0) { throw 'Offline runtime verification failed' }
if ($Stage -eq 'verify') { return }

New-Item -ItemType Directory -Path (Join-Path $runDirectory 'sandbox/output') -Force | Out-Null
$versionStamp = Join-Path $runDirectory 'frozen_manifest.sha256'
$versionHash = (Get-FileHash -LiteralPath (Join-Path $publicationBase 'manifest.json') -Algorithm SHA256).Hash
if (Test-Path -LiteralPath $versionStamp) {
    if ((Get-Content -LiteralPath $versionStamp -Raw).Trim() -ne $versionHash) {
        throw 'Existing calculation checkpoint belongs to another manifest'
    }
} else {
    Set-Content -LiteralPath $versionStamp -Value $versionHash -Encoding ascii
}

switch ($Stage) {
    'corpus' {
        # Same eight deterministic input shards, executed serially here.
        for ($shardNumber = 0; $shardNumber -lt 8; $shardNumber++) {
            & $python -B -X utf8 (Join-Path $frozen 'drivers/corpus.py') $shardNumber 8
            if ($LASTEXITCODE -ne 0) { throw "Corpus shard failed: $shardNumber" }
        }
    }
    'chunks' {
        & $python -B -X utf8 (Join-Path $frozen 'run_extractor_chunked.py') `
            --input-xlsx (Join-Path $workspace 'out_verify_v1/master_rules_table_claude_verified.xlsx') `
            --output-dir (Join-Path $runDirectory 'chunks') --chunk-size 400
        if ($LASTEXITCODE -ne 0) { throw 'Chunk extraction failed' }
    }
    'external' {
        & $python -B -X utf8 (Join-Path $frozen 'drivers/external.py')
        if ($LASTEXITCODE -ne 0) { throw 'External extraction failed' }
    }
    'singhal' {
        & $python -B -X utf8 (Join-Path $frozen 'drivers/singhal.py')
        if ($LASTEXITCODE -ne 0) { throw 'Singhal extraction failed' }
    }
}
