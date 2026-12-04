# Encode a video file to WMV9 (wmv3) + WMA with Windows' built-in encoders
# (Media Foundation via the WinRT MediaTranscoder) - the format the 360's movie
# player expects. ffmpeg cannot write WMV9.
# x360_movies.py gives it an uncompressed .avi (any video Windows can read works):
#   powershell -File x360_wmv_encode.ps1 <input> <output.wmv> <width> <height> <fps> <kbps>
param([string]$In, [string]$Out, [int]$Width, [int]$Height, [int]$Fps, [int]$Kbps)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Transcoding.MediaTranscoder, Windows.Media.Transcoding, ContentType = WindowsRuntime]
$null = [Windows.Media.MediaProperties.MediaEncodingProfile, Windows.Media.MediaProperties, ContentType = WindowsRuntime]

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
    $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
$asTaskP = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncActionWithProgress`1' })[0]

$src = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync((Resolve-Path $In).Path)) ([Windows.Storage.StorageFile])
$dir = Split-Path -Parent ([IO.Path]::GetFullPath($Out))
$folder = Await ([Windows.Storage.StorageFolder]::GetFolderFromPathAsync($dir)) ([Windows.Storage.StorageFolder])
$dst = Await ($folder.CreateFileAsync((Split-Path -Leaf $Out), [Windows.Storage.CreationCollisionOption]::ReplaceExisting)) ([Windows.Storage.StorageFile])

$p = [Windows.Media.MediaProperties.MediaEncodingProfile]::CreateWmv([Windows.Media.MediaProperties.VideoEncodingQuality]::HD720p)
$p.Video.Width = $Width; $p.Video.Height = $Height
$p.Video.FrameRate.Numerator = $Fps; $p.Video.FrameRate.Denominator = 1
$p.Video.Bitrate = $Kbps * 1000
$p.Audio.SampleRate = 48000; $p.Audio.ChannelCount = 2
# the 360 originals are WMV9 Main (WMV3) + WMA v2: force those subtypes
$p.Video.Subtype = [Windows.Media.MediaProperties.MediaEncodingSubtypes]::Wmv3
$p.Audio.Subtype = [Windows.Media.MediaProperties.MediaEncodingSubtypes]::Wma8
$p.Audio.Bitrate = 128000

$tc = New-Object Windows.Media.Transcoding.MediaTranscoder
$tc.HardwareAccelerationEnabled = $false
$prep = Await ($tc.PrepareFileTranscodeAsync($src, $dst, $p)) ([Windows.Media.Transcoding.PrepareTranscodeResult])
if (-not $prep.CanTranscode) { throw "cannot transcode: $($prep.FailureReason)" }
$task = $asTaskP.MakeGenericMethod([double]).Invoke($null, @($prep.TranscodeAsync()))
$task.Wait(-1) | Out-Null
"wrote $Out"
