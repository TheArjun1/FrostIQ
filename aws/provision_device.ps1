# Creates one IoT thing with its own certificate. Run from the project folder:
#   .\aws\provision_device.ps1 -DeviceId frostiq-dev-001 -PolicyName frostiq-device
param(
  [Parameter(Mandatory)][string]$DeviceId,
  [Parameter(Mandatory)][string]$PolicyName,
  [string]$Region = "ap-south-1"
)
$ErrorActionPreference = "Stop"
function Check { if ($LASTEXITCODE -ne 0) { throw "AWS CLI command failed" } }
$dir = "certs\$DeviceId"
if (Test-Path "$dir\private.key") { throw "$dir already has a key. Refusing to overwrite." }
New-Item -ItemType Directory -Force $dir | Out-Null
aws iot create-thing --thing-name $DeviceId --region $Region | Out-Null; Check
$arn = aws iot create-keys-and-certificate --set-as-active --region $Region `
  --certificate-pem-outfile "$dir\cert.pem" --private-key-outfile "$dir\private.key" `
  --query certificateArn --output text; Check
aws iot attach-policy --policy-name $PolicyName --target $arn --region $Region; Check
aws iot attach-thing-principal --thing-name $DeviceId --principal $arn --region $Region; Check
Invoke-WebRequest https://www.amazontrust.com/repository/AmazonRootCA1.pem -OutFile "$dir\ca.pem"
Write-Host "Provisioned $DeviceId. Certificate ARN (needed for cleanup): $arn"
Write-Host "Endpoint:"; aws iot describe-endpoint --endpoint-type iot:Data-ATS --region $Region --query endpointAddress --output text
