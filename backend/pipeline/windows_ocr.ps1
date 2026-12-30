$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$lang = [Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]::new("zh-Hans-CN")
$engine = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]::TryCreateFromLanguage($lang)
if (!$engine) { throw "Chinese OCR unavailable" }
$task = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetGenericArguments().Count -eq 1 } | Select-Object -First 1
function Wait-OcrOperation($op, $type) {
    $task.MakeGenericMethod($type).Invoke($null,@($op)).GetAwaiter().GetResult()
}
while ($line = [Console]::ReadLine()) {
    if ($line -eq 'END') { break }
    $stream = [Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]::new()
    $writer = [Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]::new($stream)
    $writer.WriteBytes([Convert]::FromBase64String($line))
    $null = Wait-OcrOperation ($writer.StoreAsync()) ([uint32])
    $stream.Seek(0)
    $decoder = Wait-OcrOperation ([Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Wait-OcrOperation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime])
    $result = Wait-OcrOperation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime])
    [Console]::WriteLine(($result.Text -replace '\s',''))
    $bitmap.Dispose()
    $writer.Dispose()
    $stream.Dispose()
}
