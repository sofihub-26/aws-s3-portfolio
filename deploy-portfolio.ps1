$ErrorActionPreference = "Stop"

$Bucket = (Read-Host "Enter the existing, globally unique S3 bucket name").Trim()
$Region = (Read-Host "Enter the AWS region (for example, ap-south-1)").Trim()
$PortfolioPath = Join-Path $PSScriptRoot "portfolio"
$ContentTypes = @{
    ".html" = "text/html; charset=utf-8"
    ".css"  = "text/css; charset=utf-8"
    ".js"   = "text/javascript; charset=utf-8"
    ".txt"  = "text/plain; charset=utf-8"
}

if ([string]::IsNullOrWhiteSpace($Bucket) -or [string]::IsNullOrWhiteSpace($Region)) {
    throw "Both bucket name and region are required."
}
if (-not (Get-Command aws -ErrorAction SilentlyContinue)) {
    throw "AWS CLI was not found. Install AWS CLI v2 and configure credentials with aws configure."
}
if (-not (Test-Path (Join-Path $PortfolioPath "index.html"))) {
    throw "Portfolio files not found at $PortfolioPath"
}

Write-Host "Uploading portfolio files to s3://$Bucket with explicit content types ..."
$Files = Get-ChildItem -Path $PortfolioPath -File -Recurse
foreach ($File in $Files) {
    $Extension = $File.Extension.ToLowerInvariant()
    $ContentType = $ContentTypes[$Extension]
    if (-not $ContentType) {
        $ContentType = "application/octet-stream"
    }
    $RelativePath = $File.FullName.Substring($PortfolioPath.Length + 1).Replace("\", "/")
    $Destination = "s3://$Bucket/$RelativePath"
    aws s3 cp "$($File.FullName)" "$Destination" --region "$Region" --content-type "$ContentType" --no-follow-symlinks
    if ($LASTEXITCODE -ne 0) {
        throw "Upload failed for $RelativePath. Verify the bucket, region, credentials, and IAM permissions."
    }
}

Write-Host "Configuring index.html and error.html as website documents ..."
aws s3 website "s3://$Bucket" --index-document index.html --error-document error.html --region "$Region"
if ($LASTEXITCODE -ne 0) {
    throw "Static website hosting configuration failed."
}

$DashWebsiteRegions = @(
    "us-east-1", "us-west-1", "us-west-2", "ap-southeast-1",
    "ap-southeast-2", "ap-northeast-1", "eu-west-1", "sa-east-1",
    "us-gov-west-1"
)
$EndpointSuffix = "amazonaws.com"
if ($Region.StartsWith("cn-")) {
    $EndpointSuffix = "amazonaws.com.cn"
}
if ($DashWebsiteRegions -contains $Region) {
    $WebsiteHost = "s3-website-$Region.$EndpointSuffix"
} else {
    $WebsiteHost = "s3-website.$Region.$EndpointSuffix"
}
$Endpoint = "http://$Bucket.$WebsiteHost"
Write-Host ""
Write-Host "Website endpoint: $Endpoint"
Write-Host "No bucket policy, ACL, or Block Public Access setting was changed."
Write-Host "Website endpoints use HTTP. Use CloudFront for HTTPS."
