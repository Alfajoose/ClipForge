# Make the packaged app smaller: one copy of ffmpeg, and none of the Qt parts ClipForge never loads.
# Run after PyInstaller, before the self-test (which then proves nothing needed was removed).
param([string]$App = "dist/ClipForge")
$ErrorActionPreference = "Stop"
$before = (Get-ChildItem $App -Recurse -File | Measure-Object Length -Sum).Sum

# ffmpeg: PyInstaller bundles imageio-ffmpeg's copy inside _internal; move it next to ClipForge.exe
# (where the app looks first) instead of keeping two 100 MB copies
$ff = Get-ChildItem "$App/_internal/imageio_ffmpeg/binaries" -Filter "ffmpeg*.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($ff) { Move-Item -Force $ff.FullName "$App/ffmpeg.exe" }
elseif (!(Test-Path "$App/ffmpeg.exe")) {
  $src = python -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"
  Copy-Item $src "$App/ffmpeg.exe"
}

# Qt modules ClipForge doesn't use (it is a Widgets app: no QML/Quick, PDF or on-screen keyboard).
# QtTest stays: the built-in self-test (--selftest) clicks and types with it
$qt = "$App/_internal/PySide6"
$drop = @(
  "Qt6Quick*.dll", "Qt6Qml*.dll", "Qt6Pdf*.dll", "Qt6VirtualKeyboard*.dll",
  "QtQuick*.pyd", "QtQml*.pyd", "QtPdf*.pyd",
  "plugins/imageformats/qpdf.dll", "plugins/platforminputcontexts", "qml"
)
foreach ($d in $drop) { Get-ChildItem -Path (Join-Path $qt $d) -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force }

$after = (Get-ChildItem $App -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("app folder: {0:N0} MB -> {1:N0} MB" -f ($before / 1MB), ($after / 1MB))
