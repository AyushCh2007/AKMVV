# Creates a two-day local CA and localhost server certificate without changing Windows trust.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$openssl = (Get-Command openssl.exe -ErrorAction Stop).Source
$directory = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) "akmvv-android-$([guid]::NewGuid())")

Push-Location -LiteralPath $directory.FullName
try {
    @'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:localhost,IP:127.0.0.1
'@ | Set-Content -LiteralPath 'localhost.ext' -Encoding ascii

    $rootOptions = @('req', '-x509', '-newkey', 'rsa:2048', '-sha256', '-noenc', '-days', '2',
        '-subj', '/CN=AKMVV Android Test CA', '-addext', 'basicConstraints=critical,CA:TRUE,pathlen:0',
        '-addext', 'keyUsage=critical,keyCertSign,cRLSign', '-keyout', 'root-key.pem', '-out', 'root.pem')
    & $openssl @rootOptions
    & $openssl req -new -newkey rsa:2048 -sha256 -noenc -subj '/CN=localhost' -keyout 'localhost-key.pem' -out 'localhost.csr'
    $leafOptions = @('x509', '-req', '-in', 'localhost.csr', '-CA', 'root.pem', '-CAkey', 'root-key.pem',
        '-CAcreateserial', '-sha256', '-days', '2', '-extfile', 'localhost.ext', '-out', 'localhost.pem')
    & $openssl @leafOptions
    & $openssl x509 -in 'root.pem' -outform DER -out 'AKMVV-Android-Test-CA.cer'
    & $openssl verify -CAfile 'root.pem' -verify_hostname 'localhost' 'localhost.pem' | Out-Host
    Remove-Item -LiteralPath 'root-key.pem','root.srl','localhost.csr','localhost.ext'
} finally {
    Pop-Location
}

$directory.FullName
