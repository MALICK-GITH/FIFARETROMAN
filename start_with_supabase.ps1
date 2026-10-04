$ErrorActionPreference = 'Stop'

# Saisie masquée : le mot de passe n'est ni placé dans le dépôt ni affiché.
$securePassword = Read-Host 'Mot de passe PostgreSQL Supabase (saisie masquée)' -AsSecureString
if ($securePassword.Length -eq 0) {
    throw 'Le mot de passe Supabase est requis pour activer le journal des actions.'
}

$pointer = [IntPtr]::Zero
try {
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
    $env:SUPABASE_AUDIT_DATABASE_URL = 'postgresql://postgres.qdhwzoqddkbvqcxgwefq@aws-0-eu-west-1.pooler.supabase.com:5432/postgres'
    $env:SUPABASE_AUDIT_DATABASE_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    & python (Join-Path $PSScriptRoot 'run.py')
    exit $LASTEXITCODE
}
finally {
    if ($pointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    }
    Remove-Item Env:SUPABASE_AUDIT_DATABASE_URL -ErrorAction SilentlyContinue
    Remove-Item Env:SUPABASE_AUDIT_DATABASE_PASSWORD -ErrorAction SilentlyContinue
    $securePassword.Dispose()
}
