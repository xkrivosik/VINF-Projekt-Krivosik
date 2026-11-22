$ErrorActionPreference = "Continue"
Remove-Item "data\wiki\shards\plainprobe.xml" -Force -ErrorAction SilentlyContinue

$t1 = Measure-Command { cmd /c "python spark\wiki_extract.py data\wiki\shards data\wiki\out_py_timing > %TEMP%\py_time2.log 2>&1" }
Write-Output ("PY_TOTAL_S " + [math]::Round($t1.TotalSeconds, 1))

$t2 = Measure-Command { cmd /c "python spark\wiki_extract_native.py data\wiki\shards_lines data\wiki\out_native > %TEMP%\jvm_time2.log 2>&1" }
Write-Output ("JVM_TOTAL_S " + [math]::Round($t2.TotalSeconds, 1))

$t3 = Measure-Command { cmd /c "python spark\join_fish_wiki.py fish_data.csv data\wiki\out_native data\wiki\joined_native > %TEMP%\join_time2.log 2>&1" }
Write-Output ("JOIN_ON_JVM_S " + [math]::Round($t3.TotalSeconds, 1))
