param([Parameter(Mandatory=$true)][string]$Spec,[Parameter(Mandatory=$true)][string]$OutputStem)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'figureprep/hancom_desktop.ps1')
if (-not (Test-HancomWorkerDesktop)) {
 $run = Invoke-HancomDesktopWorker $PSCommandPath $PSBoundParameters
 if ($run.Output) { Write-Output $run.Output }
 if ($run.Code -ne 0) { throw "Hancom worker exited with $($run.Code). $($run.Error)" }
 return
}
$stem=[IO.Path]::GetFullPath($OutputStem)
foreach($ext in @('.hwpx','.pdf','.json')){if(Test-Path -LiteralPath ($stem+$ext)){throw "Already exists: $stem$ext"}}
$specData=Get-Content -Raw -Encoding UTF8 -LiteralPath $Spec | ConvertFrom-Json
function Get-DocumentHash([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($Path)
    try { return ([BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-', '').ToLowerInvariant() }
    finally { $stream.Dispose(); $sha.Dispose() }
}
$specHashBefore=(Get-DocumentHash $Spec)
$nativeHwp=$null
$nativeWindow=$null
$ownedProcessConfirmed=$false
$nativeProcessId=0
. (Join-Path $PSScriptRoot 'figureprep/hwp_file_access.ps1')
if(-not ('MogoProbeWindowIdentity' -as [type])){
 Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class MogoProbeWindowIdentity {
 [DllImport("user32.dll")]
 public static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint processId);
}
'@
}
function Act([string]$name,[hashtable]$values){
 $a=$nativeHwp.CreateAction($name);$s=$a.CreateSet();$a.GetDefault($s)|Out-Null
 foreach($k in $values.Keys){$s.SetItem($k,$values[$k])|Out-Null}
 if(-not $a.Execute($s)){throw "Native action failed: $name"}
}
function Open-Native([string]$path) {
 if (-not $nativeHwp.Open($path, 'HWPX', 'versionwarning:false')) { throw "Hancom open failed: $path" }
 Assert-HancomDocument $nativeHwp $path
}
$sessionGuard=Enter-HancomPdfSession
try{
try{
 $processIdsBefore=@(Get-Process -Name Hwp -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
 $nativeHwp=New-Object -ComObject HWPFrame.HwpObject
 $nativeWindow=$nativeHwp.XHwpWindows.Item(0)
 [uint32]$windowProcessId=0
 [MogoProbeWindowIdentity]::GetWindowThreadProcessId([IntPtr]$nativeWindow.WindowHandle,[ref]$windowProcessId)|Out-Null
 if($windowProcessId -gt 0 -and $processIdsBefore -notcontains [int]$windowProcessId){
  [HancomBackground.Desktop]::VerifyWindow($env:HANCOM_WORKER_DESKTOP,[IntPtr]$nativeWindow.WindowHandle,$windowProcessId)
  $nativeProcessId=[int]$windowProcessId
  $ownedProcessConfirmed=$true
 }
 if(-not $ownedProcessConfirmed){throw 'Cannot verify a newly created Hancom process; document operations refused'}
 [HancomBackground.Desktop]::BindProcess($env:HANCOM_WORKER_DESKTOP,$nativeProcessId)
 $nativeWindow.Visible=$false
 $moduleName = if ($env:FIGUREPREP_HWP_MODULE) { $env:FIGUREPREP_HWP_MODULE } else { 'FilePathCheckerModuleExample' }
 $fileAccess=Initialize-HwpFileAccess $nativeHwp (Get-Process -Id $nativeProcessId).MainModule.FileName $moduleName
 Assert-HancomDocument $nativeHwp ''
 $version=[string]$nativeHwp.Version
 if($specData.template_hwpx){
  $templatePath=(Resolve-Path -LiteralPath $specData.template_hwpx).Path
  if((Get-DocumentHash $templatePath) -ne $specData.template_sha256){throw 'Diagnostic template hash mismatch'}
  Open-Native $templatePath
  $nativeHwp.HAction.Run('MoveDocEnd')|Out-Null
 }
 foreach($item in $specData.samples){
  if($item.page_break){$nativeHwp.HAction.Run('BreakPage')|Out-Null}
  Act 'InsertText' @{Text=([string]$item.id+"`r`n")}
  if($item.text_before){Act 'InsertText' @{Text=[string]$item.text_before}}
  Act 'EquationCreate' @{String=[string]$item.script;BaseUnit=1100;EqFontName='HYhwpEQ'}
  $nativeHwp.HAction.Run('MoveRight')|Out-Null
  if($item.text_after){Act 'InsertText' @{Text=[string]$item.text_after}}
  Act 'InsertText' @{Text="`r`n`r`n"}
 }
 Act 'FileSaveAs' @{FileName=($stem+'.hwpx');Format='HWPX'}
 $nativeHwp.Clear(1)|Out-Null
 Open-Native ($stem+'.hwpx')
 $timing=Save-HancomReviewPdf ($stem+'.pdf') { Act 'FileSaveAsPdf' @{FileName=($stem+'.pdf');Format='PDF'} }
 $pageCount=[int]$nativeHwp.PageCount
 $nativeHwp.Clear(1)|Out-Null
 $record=[ordered]@{engine=@{product='Hancom HwpObject';version=$version};spec_path=(Resolve-Path -LiteralPath $Spec).Path;spec_sha256=(Get-DocumentHash $Spec);hwpx_path=$stem+'.hwpx';hwpx_sha256=(Get-DocumentHash ($stem+'.hwpx'));pdf_path=$stem+'.pdf';pdf_sha256=(Get-DocumentHash ($stem+'.pdf'));page_count=$pageCount;reopened_in_hancom=$true;visual_review='pending'}
 $record['input_preserved']=($record.spec_sha256 -eq $specHashBefore)
 $record['owned_native_process']=@{ownership_confirmed=$ownedProcessConfirmed;process_id=$nativeProcessId}
 $record['worker_desktop']=$env:HANCOM_WORKER_DESKTOP
 $record['file_access_module']=$fileAccess
 $record['pdf_export']=$timing
 $record['session_wait_ms']=$sessionGuard.wait_ms
 if($specData.template_hwpx){$record['diagnostic_template']=@{path=$templatePath;sha256=(Get-DocumentHash $templatePath)}}
 $record|ConvertTo-Json -Depth 8|Set-Content -LiteralPath ($stem+'.json') -Encoding UTF8
 $record|ConvertTo-Json -Depth 8
}finally{
 if($null-ne $nativeHwp -and $ownedProcessConfirmed){$nativeHwp.Clear(1)|Out-Null;$nativeHwp.Quit()|Out-Null}
 foreach($reference in @($nativeWindow,$nativeHwp)){
  if($null-ne $reference -and [Runtime.InteropServices.Marshal]::IsComObject($reference)){
   [Runtime.InteropServices.Marshal]::FinalReleaseComObject($reference)|Out-Null
  }
 }
}
}finally{Exit-HancomPdfSession $sessionGuard}
