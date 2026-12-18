# Gera painel\painel.apk com o Android SDK e o JDK já instalados neste PC.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$sdk = "$env:LOCALAPPDATA\Android\Sdk"
$bt = "$sdk\build-tools\35.0.0"
$plataforma = "$sdk\platforms\android-35\android.jar"
$env:JAVA_HOME = (Get-ChildItem 'C:\Program Files\Java\jdk-*' | Select-Object -Last 1).FullName
$jdk = "$env:JAVA_HOME\bin"
$obj = "$PSScriptRoot\obj"
$destino = "$PSScriptRoot\..\painel\painel.apk"

if (Test-Path $obj) { Remove-Item $obj -Recurse -Force }
New-Item -ItemType Directory -Force "$obj\classes", "$obj\dex", "$PSScriptRoot\res\drawable-hdpi" | Out-Null

# o ícone é o mesmo da página do painel
python -B -c "import sys; sys.path.insert(0, sys.argv[1]); import painel; open(sys.argv[2], 'wb').write(painel.criar_icone(72))" "$PSScriptRoot\..\painel" "$PSScriptRoot\res\drawable-hdpi\icone.png"

& "$bt\aapt2.exe" compile --dir "$PSScriptRoot\res" -o "$obj\res.zip"
& "$bt\aapt2.exe" link -I $plataforma --manifest "$PSScriptRoot\AndroidManifest.xml" --java "$obj\R" -o "$obj\base.apk" "$obj\res.zip"
& "$jdk\javac.exe" -nowarn -Xlint:-options -encoding UTF-8 --release 8 -classpath $plataforma -d "$obj\classes" (Get-ChildItem "$PSScriptRoot\src" -Recurse -Filter *.java).FullName "$obj\R\br\painel\pc\R.java"
$classes = (Get-ChildItem "$obj\classes" -Recurse -Filter *.class).FullName
& "$bt\d8.bat" --release --min-api 8 --lib $plataforma --output "$obj\dex" @classes
& "$jdk\jar.exe" -uf "$obj\base.apk" -C "$obj\dex" classes.dex
& "$bt\zipalign.exe" -f 4 "$obj\base.apk" "$obj\alinhado.apk"

# a mesma chave precisa ser mantida para o tablet aceitar atualizações do app
$chave = "$PSScriptRoot\chave.keystore"
if (-not (Test-Path $chave)) {
    & "$jdk\keytool.exe" -genkeypair -keystore $chave -storetype PKCS12 -storepass android -keypass android -alias painel -keyalg RSA -keysize 2048 -sigalg SHA1withRSA -validity 10000 -dname "CN=Painel do PC"
}
& "$bt\apksigner.bat" sign --ks $chave --ks-pass pass:android --min-sdk-version 8 --v1-signing-enabled true --v2-signing-enabled false --v3-signing-enabled false --v4-signing-enabled false --out $destino "$obj\alinhado.apk"
& "$bt\apksigner.bat" verify --verbose --min-sdk-version 8 $destino
Remove-Item $obj -Recurse -Force
Get-Item $destino | Select-Object FullName, Length
