# Stiahne Lucene 10.6.0 JAR-y z Maven Central do <projekt>\lib
#   powershell -File lucene\dl_jars.ps1
$lib = Join-Path (Split-Path $PSScriptRoot -Parent) 'lib'
New-Item -ItemType Directory -Force -Path $lib | Out-Null
foreach ($a in @('lucene-core', 'lucene-analysis-common', 'lucene-queryparser')) {
    $url = "https://repo1.maven.org/maven2/org/apache/lucene/$a/10.6.0/$a-10.6.0.jar"
    Invoke-WebRequest -Uri $url -OutFile (Join-Path $lib "$a-10.6.0.jar")
}
Get-ChildItem $lib | Select-Object Name, Length
