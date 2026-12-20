<#
.SYNOPSIS
  Build, deploy, and sync FoodRelay (S3 + CloudFront + HTTP API + Lambda + DynamoDB)
  with zero local server dependency.
#>
param(
  [string]$StackName = "foodrelay-stack",
  [string]$Region = "ap-south-1"
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$WebDir = Join-Path $RepoRoot "web"

function Resolve-Tool([string]$Name, [string[]]$Candidates) {
  $cmd = Get-Command $Name -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  foreach ($path in $Candidates) {
    if (Test-Path $path) { return $path }
  }
  throw "Could not find '$Name'. Install it or add it to PATH."
}

$AwsExe = Resolve-Tool "aws" @(
  "$env:LOCALAPPDATA\Programs\Amazon\AWSCLIV2\aws.exe",
  "C:\Program Files\Amazon\AWSCLIV2\aws.exe"
)
$SamExe = Resolve-Tool "sam" @(
  "C:\Program Files\Amazon\AWSSAMCLI\bin\sam.cmd",
  "$env:LOCALAPPDATA\Programs\Amazon\AWSSAMCLI\bin\sam.cmd"
)

Push-Location $RepoRoot
try {
  Write-Host "==> Verifying AWS identity..." -ForegroundColor Cyan
  & $AwsExe sts get-caller-identity --region $Region

  Write-Host "==> Validating SAM template..." -ForegroundColor Cyan
  & $SamExe validate --template-file template.yaml --region $Region

  Write-Host "==> Building Lambda artifact..." -ForegroundColor Cyan
  & $SamExe build --template-file template.yaml

  Write-Host "==> Checking existing stack status..." -ForegroundColor Cyan
  $ExistingStatus = & $AwsExe cloudformation describe-stacks `
    --stack-name $StackName `
    --region $Region `
    --query "Stacks[0].StackStatus" `
    --output text 2>$null
  if ($LASTEXITCODE -eq 0 -and $ExistingStatus -eq "ROLLBACK_COMPLETE") {
    Write-Host "    Deleting previous ROLLBACK_COMPLETE stack '$StackName'..." -ForegroundColor Yellow
    & $AwsExe cloudformation delete-stack --stack-name $StackName --region $Region
    & $AwsExe cloudformation wait stack-delete-complete --stack-name $StackName --region $Region
  }

  Write-Host "==> Deploying stack '$StackName' in '$Region'..." -ForegroundColor Cyan
  & $SamExe deploy `
    --stack-name $StackName `
    --region $Region `
    --resolve-s3 `
    --capabilities CAPABILITY_IAM `
    --no-confirm-changeset `
    --no-fail-on-empty-changeset
  if ($LASTEXITCODE -ne 0) { throw "SAM deploy failed." }

  Write-Host "==> Reading stack outputs..." -ForegroundColor Cyan
  $OutputsRaw = & $AwsExe cloudformation describe-stacks `
    --stack-name $StackName `
    --region $Region `
    --query "Stacks[0].Outputs" `
    --output json
  if ($LASTEXITCODE -ne 0) { throw "Failed to describe stack outputs." }
  $Outputs = @{}
  foreach ($item in ($OutputsRaw | ConvertFrom-Json)) {
    $Outputs[$item.OutputKey] = $item.OutputValue
  }

  $Bucket = $Outputs["WebBucketName"]
  $WebUrl = $Outputs["WebUrl"]
  $ApiUrl = $Outputs["ApiUrl"]
  if (-not $Bucket -or -not $WebUrl -or -not $ApiUrl) {
    throw "Missing expected stack outputs (WebBucketName / WebUrl / ApiUrl)."
  }

  Write-Host "==> Uploading web/ assets to s3://$Bucket/ ..." -ForegroundColor Cyan
  & $AwsExe s3 sync $WebDir "s3://$Bucket/" `
    --delete `
    --cache-control "no-store" `
    --region $Region
  if ($LASTEXITCODE -ne 0) { throw "S3 sync failed." }

  Write-Host ""
  Write-Host "FoodRelay AWS deployment complete!" -ForegroundColor Green
  Write-Host "  Live HTTPS Web URL : $WebUrl"
  Write-Host "  Source (Phone 1)   : $WebUrl/source?student=ST04"
  Write-Host "  Receiver (Phone 2) : $WebUrl/receiver?student=ST01"
  Write-Host "  Monitor (Laptop)   : $WebUrl/monitor"
  Write-Host "  Direct API Gateway : $ApiUrl"
  Write-Host "  DynamoDB Table     : $($Outputs['TableName'])"
}
finally {
  Pop-Location
}
