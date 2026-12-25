# 배포용 키로 서명한 설치 파일을 만든다.
#   .\android\release.ps1
# 키가 없으면 처음 한 번 만든다. 비밀번호는 물어보기만 하고 어디에도 저장하지 않는다.
# 키 파일이나 비밀번호를 잃으면 같은 앱으로 업데이트할 수 없다. 둘 다 따로 보관한다.
param([string]$KeyStore = (Join-Path $HOME "keys\jigeumchulbal.jks"))
$ErrorActionPreference = "Stop"

function Read-Password([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    return [System.Net.NetworkCredential]::new("", $secure).Password
}

$properties = Join-Path $PSScriptRoot "local.properties"
if (-not (Test-Path $properties) -or -not (Select-String -Path $properties -Pattern "^server\.baseUrl=https" -Quiet)) {
    throw "android/local.properties의 server.baseUrl이 배포 서버 주소(https)가 아닙니다."
}

# 이미 정해 두었으면(자동 시험) 묻지 않는다.
$asked = -not $env:JIGEUM_KEY_PASSWORD
$isNew = -not (Test-Path $KeyStore)
try {
    if ($asked) {
        $env:JIGEUM_KEY_PASSWORD = Read-Password "키 비밀번호(6자 이상)"
        if ($isNew -and (Read-Password "한 번 더") -cne $env:JIGEUM_KEY_PASSWORD) {
            throw "두 비밀번호가 다릅니다."
        }
    }
    if ($env:JIGEUM_KEY_PASSWORD.Length -lt 6) { throw "비밀번호는 6자 이상이어야 합니다." }
    if ($isNew) {
        New-Item -ItemType Directory -Force (Split-Path $KeyStore) | Out-Null
        keytool -genkeypair -keystore $KeyStore -storetype PKCS12 -alias jigeumchulbal `
            -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=jigeumchulbal" `
            -storepass:env JIGEUM_KEY_PASSWORD
        if ($LASTEXITCODE -ne 0) { throw "키를 만들지 못했습니다." }
        Write-Host "새 키를 만들었습니다: $KeyStore"
    }
    $env:JIGEUM_KEYSTORE = $KeyStore
    Push-Location $PSScriptRoot
    # 설정을 저장해 두는 기능은 환경 변수의 비밀번호까지 파일에 남기므로 여기서는 끈다
    try { & .\gradlew.bat :app:assembleRelease --no-configuration-cache } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "빌드하지 못했습니다. 비밀번호가 맞는지도 확인하세요." }
} finally {
    Remove-Item Env:JIGEUM_KEYSTORE -ErrorAction SilentlyContinue
    if ($asked) { Remove-Item Env:JIGEUM_KEY_PASSWORD -ErrorAction SilentlyContinue }
}
# 앱이 죽은 기록의 줄인 이름을 되돌릴 때 쓴다. 다음 빌드가 덮어쓰므로 판마다 따로 보관한다.
$output = Join-Path $PSScriptRoot "app\build\outputs"
$version = (Get-Content (Join-Path $output "apk\release\output-metadata.json") -Raw | ConvertFrom-Json).elements[0].versionName
$mapping = Join-Path (Split-Path $KeyStore) "mapping-$version.zip"
Compress-Archive (Join-Path $output "mapping\release\mapping.txt") $mapping -Force
Write-Host "이름 되돌림표: $mapping"
Write-Host "설치 파일: $(Join-Path $PSScriptRoot 'app\build\outputs\apk\release\app-release.apk')"
