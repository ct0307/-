[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$PptPath,

    [Parameter(Mandatory = $true)]
    [string]$OutputDir,

    [ValidateRange(640, 7680)]
    [int]$PngWidth = 1920
)

$ErrorActionPreference = 'Stop'

# 仅导出已有成稿；不运行生成器，不保存或改写原始 PPTX。
$resolvedPpt = (Resolve-Path -LiteralPath $PptPath -ErrorAction Stop).ProviderPath
if (-not (Test-Path -LiteralPath $resolvedPpt -PathType Leaf)) {
    throw '输入路径必须是已有的 PPTX 文件。'
}
if ([IO.Path]::GetExtension($resolvedPpt) -ine '.pptx') {
    throw '本脚本只接受 .pptx 成稿。'
}

$resolvedOutput = [IO.Path]::GetFullPath($OutputDir)
if (Test-Path -LiteralPath $resolvedOutput -PathType Leaf) {
    throw '输出目录路径被文件占用。'
}
$pdfPath = Join-Path $resolvedOutput (([IO.Path]::GetFileNameWithoutExtension($resolvedPpt)) + '.pdf')

# 不覆盖此前预览；重试时请传入新的输出目录或先自行处理旧结果。
if (Test-Path -LiteralPath $resolvedOutput -PathType Container) {
    $existingPng = Get-ChildItem -LiteralPath $resolvedOutput -File -Filter 'slide-*.png'
    if ((Test-Path -LiteralPath $pdfPath) -or @($existingPng).Count -gt 0) {
        throw '输出目录已有同名 PDF 或逐页 PNG，请改用新的输出目录。'
    }
}

# PowerPoint COM 可能复用桌面会话；已有进程时拒绝启动，防止 Quit 关闭用户文件。
if (@(Get-Process -Name 'POWERPNT' -ErrorAction SilentlyContinue).Count -gt 0) {
    throw '检测到已有 PowerPoint 进程。请保存并关闭 PowerPoint 后再运行渲染脚本。'
}

function Release-ComReference {
    param([object]$Value)
    if ($null -ne $Value -and [Runtime.InteropServices.Marshal]::IsComObject($Value)) {
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($Value)
    }
}

$application = $null
$presentations = $null
$presentation = $null
$slides = $null
$pageSetup = $null
$cleanupErrors = [Collections.Generic.List[string]]::new()
$exportedSlides = [Collections.Generic.List[string]]::new()
$slideCount = 0

try {
    [void](New-Item -ItemType Directory -Path $resolvedOutput -Force)
    $application = New-Object -ComObject 'PowerPoint.Application'
    $application.DisplayAlerts = 1 # ppAlertsNone：导出过程中不弹出交互提示。
    $application.AutomationSecurity = 3 # 禁止文档宏；不修改系统信任设置。
    $presentations = $application.Presentations

    # 参数顺序：文件名、ReadOnly、Untitled、WithWindow。0 表示不显示文稿窗口。
    # 不设置 Application.Visible=false，避免 PowerPoint 拒绝隐藏窗口的异常。
    $presentation = $presentations.Open($resolvedPpt, -1, 0, 0)
    $slides = $presentation.Slides
    $slideCount = $slides.Count
    if ($slideCount -lt 1) {
        throw 'PPTX 没有可导出的幻灯片。'
    }

    $pageSetup = $presentation.PageSetup
    $pngHeight = [int][Math]::Round($PngWidth * $pageSetup.SlideHeight / $pageSetup.SlideWidth)

    # 32 为 ppSaveAsPDF；目标扩展名是 PDF，原始 PPTX 始终只读。
    $presentation.SaveAs($pdfPath, 32)
    for ($index = 1; $index -le $slideCount; $index++) {
        $slide = $null
        try {
            $slide = $slides.Item($index)
            $pngPath = Join-Path $resolvedOutput ('slide-{0:D2}.png' -f $index)
            $slide.Export($pngPath, 'PNG', $PngWidth, $pngHeight)
            if (-not (Test-Path -LiteralPath $pngPath -PathType Leaf) -or (Get-Item -LiteralPath $pngPath).Length -eq 0) {
                throw "第 $index 页 PNG 导出失败或文件为空。"
            }
            $exportedSlides.Add($pngPath)
        }
        finally {
            Release-ComReference $slide
            $slide = $null
        }
    }

    if (-not (Test-Path -LiteralPath $pdfPath -PathType Leaf) -or (Get-Item -LiteralPath $pdfPath).Length -eq 0) {
        throw 'PDF 导出失败或文件为空。'
    }
}
finally {
    # 无论导出成功与否，均关闭文稿、退出本次创建的应用，并释放所有 COM 引用。
    if ($null -ne $presentation) {
        try { $presentation.Close() }
        catch { $cleanupErrors.Add('关闭文稿失败：' + $_.Exception.Message) }
    }
    if ($null -ne $application) {
        try { $application.Quit() }
        catch { $cleanupErrors.Add('退出 PowerPoint 失败：' + $_.Exception.Message) }
    }
    foreach ($comReference in @($pageSetup, $slides, $presentation, $presentations, $application)) {
        try { Release-ComReference $comReference }
        catch { $cleanupErrors.Add('释放 COM 引用失败：' + $_.Exception.Message) }
    }
    $pageSetup = $null
    $slides = $null
    $presentation = $null
    $presentations = $null
    $application = $null
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
    foreach ($cleanupError in $cleanupErrors) { Write-Warning $cleanupError }
}

if ($cleanupErrors.Count -gt 0) {
    throw '文件已导出，但 COM 清理出现异常，请核查 PowerPoint 进程。'
}

# 输出可供后续视觉复核使用的文件清单。
[pscustomobject]@{
    Source = $resolvedPpt
    Pdf = $pdfPath
    SlideCount = $slideCount
    PngWidth = $PngWidth
    PngHeight = $pngHeight
    PngFiles = $exportedSlides.ToArray()
} | ConvertTo-Json -Depth 3
