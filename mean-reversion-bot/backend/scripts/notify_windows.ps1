# Stage 3: native Windows toast notification for Gold Breakout signals.
# Shows BUY/SELL, entry, stop, target, timeframe, strategy, signal time;
# plays a looping alarm sound; clicking opens the platform's /experiments page.
# Works when launched from any process (Task Scheduler, worker, VS Code) on
# Windows 10/11 via the WinRT toast API under the PowerShell AUMID.
param(
    [Parameter(Mandatory = $true)][string]$Title,
    [Parameter(Mandatory = $true)][string]$Message,
    [string]$LaunchUrl = "http://localhost:3000/experiments",
    [string]$Sound = "ms-winsoundevent:Notification.Looping.Alarm"
)

$ErrorActionPreference = "Stop"

try {
    $null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
    $null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]

    $safeTitle = [System.Security.SecurityElement]::Escape($Title)
    $safeMessage = [System.Security.SecurityElement]::Escape($Message)
    $safeUrl = [System.Security.SecurityElement]::Escape($LaunchUrl)

    $xmlText = @"
<toast activationType="protocol" launch="$safeUrl" scenario="reminder">
  <visual>
    <binding template="ToastGeneric">
      <text>$safeTitle</text>
      <text>$safeMessage</text>
    </binding>
  </visual>
  <audio src="$Sound" loop="true"/>
</toast>
"@

    $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
    $xml.LoadXml($xmlText)
    $toast = New-Object Windows.UI.Notifications.ToastNotification($xml)
    $appId = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
    exit 0
}
catch {
    # Fallback: console beep triple + balloon tip (still visible/sound without WinRT).
    try {
        Add-Type -AssemblyName System.Windows.Forms
        $notify = New-Object System.Windows.Forms.NotifyIcon
        $notify.Icon = [System.Drawing.SystemIcons]::Information
        $notify.Visible = $true
        $notify.ShowBalloonTip(10000, $Title, $Message, [System.Windows.Forms.ToolTipIcon]::Warning)
        Start-Sleep -Seconds 11
        $notify.Dispose()
        exit 0
    }
    catch {
        [console]::beep(880, 400); [console]::beep(880, 400); [console]::beep(880, 400)
        exit 1
    }
}
