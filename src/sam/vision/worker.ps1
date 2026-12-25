# SAM's helper for pictures. One process per job, started by worker.py, which can end it at any
# time. It gets one line of JSON and then the bytes of a picture on standard input, and answers
# with lines of JSON. It writes no files and has no use for the network.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$stdin = [Console]::OpenStandardInput()

function Read-Line {
  $line = New-Object IO.MemoryStream
  while (($byte = $stdin.ReadByte()) -ge 0 -and $byte -ne 10) { $line.WriteByte($byte) }
  [Text.Encoding]::UTF8.GetString($line.ToArray())
}
function Send($answer) { [Console]::WriteLine((ConvertTo-Json $answer -Compress -Depth 6)) }

$job = ConvertFrom-Json (Read-Line)

function Initialize-Pictures {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapEncoder, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
  $all = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
  $script:ofResult = $all | Where-Object {
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
  $script:ofAction = $all | Where-Object {
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
}
function Wait-Result($operation, [Type]$type) {
  $script:ofResult.MakeGenericMethod($type).Invoke($null, @($operation)).GetAwaiter().GetResult()
}
function Wait-Action($action) {
  $null = $script:ofAction.Invoke($null, @($action)).GetAwaiter().GetResult()
}
function Read-Data {
  $data = New-Object IO.MemoryStream
  $stdin.CopyTo($data)
  $data.Position = 0
  [IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($data)
}
function Open-Picture($stream) {
  $decoder = Wait-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) (
    [Windows.Graphics.Imaging.BitmapDecoder])
  $script:onWhite = [string]$decoder.BitmapAlphaMode -ne 'Ignore'
  if ($script:onWhite) { Add-Type -AssemblyName System.Drawing }
  # The size stands in the header, so a picture that would fill the memory is never unpacked.
  if ([uint64]$decoder.PixelWidth * $decoder.PixelHeight -gt $job.max_pixels) { throw 'SAM:too_big' }
  $decoder
}
function Get-Pixels($decoder, [double]$scale) {
  $change = New-Object Windows.Graphics.Imaging.BitmapTransform
  $change.ScaledWidth = [uint32][Math]::Max(1, [Math]::Round($decoder.PixelWidth * $scale))
  $change.ScaledHeight = [uint32][Math]::Max(1, [Math]::Round($decoder.PixelHeight * $scale))
  $change.InterpolationMode = 'Fant'
  if (-not $script:onWhite) {
    return Wait-Result ($decoder.GetSoftwareBitmapAsync('Bgra8', 'Ignore', $change,
        'RespectExifOrientation', 'DoNotColorManage')) ([Windows.Graphics.Imaging.SoftwareBitmap])
  }
  # What is see-through would turn black, and black letters on it would be lost.
  $raw = (Wait-Result ($decoder.GetPixelDataAsync('Bgra8', 'Straight', $change,
        'RespectExifOrientation', 'DoNotColorManage')) (
      [Windows.Graphics.Imaging.PixelDataProvider])).DetachPixelData()
  $wide, $high = [int]$change.ScaledWidth, [int]$change.ScaledHeight
  $isTurned = $decoder.OrientedPixelWidth -ne $decoder.PixelWidth
  if ($isTurned) { $wide, $high = $high, $wide }
  $format = [Drawing.Imaging.PixelFormat]
  $area = New-Object Drawing.Rectangle 0, 0, $wide, $high
  $clear = New-Object Drawing.Bitmap $wide, $high, $format::Format32bppArgb
  $white = New-Object Drawing.Bitmap $wide, $high, $format::Format32bppRgb
  $bits = $clear.LockBits($area, 'WriteOnly', $format::Format32bppArgb)
  [Runtime.InteropServices.Marshal]::Copy($raw, 0, $bits.Scan0, $raw.Length)
  $clear.UnlockBits($bits)
  $paint = [Drawing.Graphics]::FromImage($white)
  $paint.Clear([Drawing.Color]::White)
  $paint.DrawImage($clear, $area)
  $paint.Dispose()
  $bits = $white.LockBits($area, 'ReadOnly', $format::Format32bppRgb)
  [Runtime.InteropServices.Marshal]::Copy($bits.Scan0, $raw, 0, $raw.Length)
  $white.UnlockBits($bits)
  $clear.Dispose(); $white.Dispose()
  $buffer = [Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($raw)
  [Windows.Graphics.Imaging.SoftwareBitmap]::CreateCopyFromBuffer($buffer, 'Bgra8', $wide, $high,
    'Ignore')
}
function New-Reader {
  $known = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
  $wanted = $known | Where-Object { $_.LanguageTag -like 'en*' } | Select-Object -First 1
  if ($null -eq $wanted) { $wanted = $known | Select-Object -First 1 }
  if ($null -eq $wanted) { throw 'SAM:no_language' }
  $script:language = $wanted.LanguageTag
  [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($wanted)
}
function Read-Pixels($reader, $pixels, [double]$scale) {
  $result = Wait-Result ($reader.RecognizeAsync($pixels)) ([Windows.Media.Ocr.OcrResult])
  foreach ($line in $result.Lines) {
    $left = $top = [double]::MaxValue; $right = $bottom = 0
    foreach ($word in $line.Words) {
      $box = $word.BoundingRect
      $left = [Math]::Min($left, $box.X); $top = [Math]::Min($top, $box.Y)
      $right = [Math]::Max($right, $box.X + $box.Width)
      $bottom = [Math]::Max($bottom, $box.Y + $box.Height)
    }
    @{ text = $line.Text; box = @($left, $top, $right, $bottom |
        ForEach-Object { [int][Math]::Round($_ / $scale) }) }
  }
}
function Get-Middle($lines) {
  $heights = @($lines | ForEach-Object { $_.box[3] - $_.box[1] } | Sort-Object)
  if ($heights.Count) { $heights[[int][Math]::Floor($heights.Count / 2)] } else { 0 }
}
function Read-Picture($decoder, $reader) {
  # Turned pictures keep the turned size, so the decoder's oriented size counts.
  $limit = [double][Windows.Media.Ocr.OcrEngine]::MaxImageDimension
  $longest = [double][Math]::Max($decoder.PixelWidth, $decoder.PixelHeight)
  $scale = [Math]::Min(1.0, $limit / $longest)
  $lines = @(Read-Pixels $reader (Get-Pixels $decoder $scale) $scale)
  $middle = Get-Middle $lines
  if ($middle -lt 18 -and $longest -le 2600) {  # Small letters: look again, twice as big.
    $bigger = [Math]::Min(2.0, $limit / $longest)
    $again = @(Read-Pixels $reader (Get-Pixels $decoder $bigger) $bigger)
    $count = { param($some) ($some | ForEach-Object { $_.text.Length } | Measure-Object -Sum).Sum }
    if ((& $count $again) -ge (& $count $lines)) { $lines = $again; $scale = $bigger }
  }
  @{ width = [int]$decoder.OrientedPixelWidth; height = [int]$decoder.OrientedPixelHeight
     scale = $scale; lines = @($lines) }
}
function ConvertTo-Jpeg($decoder, [int]$side) {
  $longest = [Math]::Max($decoder.PixelWidth, $decoder.PixelHeight)
  $pixels = Get-Pixels $decoder ([Math]::Min(1.0, $side / $longest))
  $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
  $encoder = Wait-Result ([Windows.Graphics.Imaging.BitmapEncoder]::CreateAsync(
      [Windows.Graphics.Imaging.BitmapEncoder]::JpegEncoderId, $stream)) (
    [Windows.Graphics.Imaging.BitmapEncoder])
  $encoder.SetSoftwareBitmap($pixels)
  Wait-Action ($encoder.FlushAsync())
  ConvertTo-Text $stream
}
function ConvertTo-Text($stream) {
  $copy = New-Object IO.MemoryStream
  $stream.Seek(0)
  [IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream).CopyTo($copy)
  [Convert]::ToBase64String($copy.ToArray())
}

# Windows of other programs, through the interface that screen readers use.

function Get-Elements([long]$window) {
  Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, UIAutomationClientsideProviders
  # Without this, buttons and fields of older programs are only nameless areas. It only works
  # after something was asked once.
  $null = [Windows.Automation.AutomationElement]::RootElement.Current.Name
  [Windows.Automation.ClientSettings]::RegisterClientSideProviders(
    [UIAutomationClientsideProviders.UIAutomationClientSideProviders]::ClientSideProviderDescriptionTable)
  $of = [Windows.Automation.AutomationElement]
  $cache = New-Object Windows.Automation.CacheRequest
  foreach ($property in $of::NameProperty, $of::ControlTypeProperty, $of::IsEnabledProperty,
    $of::BoundingRectangleProperty, $of::IsPasswordProperty, $of::IsOffscreenProperty,
    $of::RuntimeIdProperty, $of::HelpTextProperty) { $cache.Add($property) }
  $cache.TreeFilter = [Windows.Automation.Automation]::ControlViewCondition
  $top = $of::FromHandle([IntPtr]$window)
  $active = $cache.Activate()
  try { $top.FindAll('Descendants', [Windows.Automation.Automation]::ControlViewCondition) }
  finally { $active.Dispose() }
}
function Get-Name($info) {
  $name = [string]$info.Name
  if ($name.Length -gt 200) { $name.Substring(0, 200) } else { $name }
}
function Get-Id($element) {
  $element.GetCachedPropertyValue([Windows.Automation.AutomationElement]::RuntimeIdProperty) -join '.'
}
function Get-Way($element) {
  foreach ($way in 'Invoke', 'Toggle', 'SelectionItem', 'ExpandCollapse') {
    $pattern = $null
    $kind = ('Windows.Automation.' + $way + 'Pattern') -as [Type]
    if ($element.TryGetCurrentPattern($kind::Pattern, [ref]$pattern)) { return @($way, $pattern) }
  }
}
function Find-Element($window, [string]$id) {
  foreach ($element in Get-Elements $window) { if ((Get-Id $element) -eq $id) { return $element } }
  throw 'SAM:gone'
}

try {
  switch ($job.job) {
    'languages' {
      Initialize-Pictures
      Send @{ languages = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages |
            ForEach-Object { $_.LanguageTag }) }
    }
    'read' {
      Initialize-Pictures
      $picture = Open-Picture (Read-Data)
      $reader = New-Reader
      $answer = Read-Picture $picture $reader
      if ($script:onWhite -and -not $answer.lines.Count) {  # Maybe light letters on nothing.
        $script:onWhite = $false
        $answer = Read-Picture $picture $reader
      }
      $answer.language = $script:language
      $answer.pages = [int]$picture.FrameCount
      Send $answer
    }
    'jpeg' {
      Initialize-Pictures
      $picture = Open-Picture (Read-Data)
      Send @{ jpeg = (ConvertTo-Jpeg $picture $job.side) }
    }
    'pdf' {
      Initialize-Pictures
      $null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
      $document = Wait-Result ([Windows.Data.Pdf.PdfDocument]::LoadFromStreamAsync((Read-Data))) (
        [Windows.Data.Pdf.PdfDocument])
      if ($document.IsPasswordProtected) { throw 'SAM:locked' }
      $reader = if ($job.want -eq 'text') { New-Reader }
      Send @{ pages = [int]$document.PageCount }
      $last = [Math]::Min($document.PageCount, $job.first + $job.count - 1)
      for ($number = $job.first; $number -le $last; $number++) {
        $page = $document.GetPage($number - 1)
        $options = New-Object Windows.Data.Pdf.PdfPageRenderOptions
        $longest = [Math]::Max($page.Size.Width, $page.Size.Height)
        $options.DestinationWidth = [uint32][Math]::Max(1,
          [Math]::Round($page.Size.Width / $longest * $job.side))
        $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
        Wait-Action ($page.RenderToStreamAsync($stream, $options))
        $page.Dispose()
        $picture = Open-Picture $stream
        if ($job.want -eq 'text') {
          $answer = Read-Picture $picture $reader
          $answer.language = $script:language
        } else { $answer = @{ jpeg = (ConvertTo-Jpeg $picture $job.side) } }
        $answer.page = [int]$number
        Send $answer
      }
    }
    'elements' {
      $found = @()
      $total = 0
      foreach ($element in Get-Elements $job.window) {
        $cached = $element.Cached
        $box = $cached.BoundingRectangle
        if ($cached.IsOffscreen -or $box.IsEmpty -or $box.Width -lt 2 -or $box.Height -lt 2) { continue }
        $total++
        if ($found.Count -ge $job.limit) { continue }
        $found += @{ id = (Get-Id $element); name = (Get-Name $cached); enabled = $cached.IsEnabled
          kind = $cached.ControlType.ProgrammaticName.Replace('ControlType.', '').ToLower()
          password = $cached.IsPassword
          box = @([int]$box.Left, [int]$box.Top, [int]$box.Right, [int]$box.Bottom) }
      }
      Send @{ elements = @($found); total = $total }
    }
    'press' {
      $element = Find-Element $job.window $job.id
      $now = $element.Current
      if ((Get-Name $now) -ne $job.name -or -not $now.IsEnabled -or $now.IsPassword) { throw 'SAM:changed' }
      $way = Get-Way $element
      if ($null -eq $way) { throw 'SAM:cannot_press' }
      Send @{ started = $true }
      switch ($way[0]) {
        'Invoke' { $way[1].Invoke() }
        'Toggle' { $way[1].Toggle() }
        'SelectionItem' { $way[1].Select() }
        'ExpandCollapse' {
          if ($way[1].Current.ExpandCollapseState -eq 'Collapsed') { $way[1].Expand() }
          else { $way[1].Collapse() }
        }
      }
      Send @{ pressed = $way[0] }
    }
    'fill' {
      $element = Find-Element $job.window $job.id
      $now = $element.Current
      if ((Get-Name $now) -ne $job.name -or -not $now.IsEnabled -or $now.IsPassword) { throw 'SAM:changed' }
      $pattern = $null
      if (-not $element.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern, [ref]$pattern) -or
        $pattern.Current.IsReadOnly) { throw 'SAM:cannot_fill' }
      Send @{ started = $true }
      $pattern.SetValue([string]$job.text)
      Send @{ matches = ($pattern.Current.Value.TrimEnd() -eq ([string]$job.text).TrimEnd()) }
    }
    'cameras' {
      Initialize-Pictures
      $null = [Windows.Devices.Enumeration.DeviceInformation, Windows.Devices.Enumeration, ContentType = WindowsRuntime]
      $found = Wait-Result ([Windows.Devices.Enumeration.DeviceInformation]::FindAllAsync(
          [Windows.Devices.Enumeration.DeviceClass]::VideoCapture)) (
        [Windows.Devices.Enumeration.DeviceInformationCollection])
      Send @{ cameras = @($found | ForEach-Object { @{ id = $_.Id; name = $_.Name; on = $_.IsEnabled } }) }
    }
    'camera' {
      # The camera is on from here until this process ends, which releases it in any case.
      Initialize-Pictures
      $null = [Windows.Media.Capture.MediaCapture, Windows.Media, ContentType = WindowsRuntime]
      $null = [Windows.Media.MediaProperties.ImageEncodingProperties, Windows.Media, ContentType = WindowsRuntime]
      $camera = New-Object Windows.Media.Capture.MediaCapture
      try {
        $settings = New-Object Windows.Media.Capture.MediaCaptureInitializationSettings
        $settings.VideoDeviceId = $job.id
        $settings.StreamingCaptureMode = 'Video'  # Never the microphone.
        Wait-Action ($camera.InitializeAsync($settings))
        Send @{ ready = $true }
        while ((Read-Line) -eq 'picture') {
          $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
          Wait-Action ($camera.CapturePhotoToStreamAsync(
              [Windows.Media.MediaProperties.ImageEncodingProperties]::CreateJpeg(), $stream))
          Send @{ jpeg = (ConvertTo-Text $stream) }
        }
      } finally { $camera.Dispose() }
      Send @{ released = $true }
    }
    default { throw 'SAM:unknown_job' }
  }
} catch {
  $cause = $_.Exception
  while ($null -ne $cause.InnerException) { $cause = $cause.InnerException }
  # Only a code: the text of an error could repeat what stands in a picture or window.
  $code = if ($cause.Message -like 'SAM:*') { $cause.Message.Substring(4) } else {
    '0x{0:X8}' -f $cause.HResult }
  Send @{ problem = $code; kind = $cause.GetType().Name }
}
