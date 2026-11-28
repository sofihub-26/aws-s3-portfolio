# AWS S3 Storage Management & Portfolio Website

CloudDock is a beginner-friendly Flask application for learning Amazon S3 with real AWS operations. It lists and creates buckets, uploads and manages objects through Boto3, displays live bucket statistics, inspects access controls, teaches storage classes, and includes a standalone static portfolio ready for S3 website hosting.

AWS credentials are read by the AWS SDK's standard credential provider chain. They are never embedded in the frontend or displayed by the application. AWS operations require an AWS account, working credentials, network access, and suitable IAM permissions.

## Contents

- [Features](#features)
- [Architecture](#architecture)
- [Requirements](#requirements)
- [AWS setup](#aws-setup)
- [Install and run on Windows](#install-and-run-on-windows)
- [Using the application](#using-the-application)
- [Temporary Cloudflare tunnel](#optional-temporary-cloudflare-quick-tunnel)
- [Deploy the static portfolio](#deploy-the-static-portfolio-to-s3)
- [Troubleshooting](#troubleshooting)
- [Cost and security warnings](#cost-and-security-warnings)

## Features

- Live bucket, object, region, and storage information from Amazon S3; unavailable data is reported as unavailable rather than replaced with sample values.
- Create buckets in selected regions and select existing buckets. Bucket deletion is permitted only after checking that the bucket contains no current objects, versions, or delete markers.
- Upload one or more files directly to S3, select a valid storage class, search/filter objects, and generate five-minute presigned view/download URLs.
- Delete objects with a confirmation dialog. In versioned buckets, a normal `DeleteObject` request creates a delete marker; previous versions remain stored and may continue to incur charges.
- Read-only view of the selected bucket's public access block and bucket policy.
- Storage class reference, charts based on the selected bucket's actual objects, and current-session operation history.
- AWS configuration page checks whether credentials are available, retrieves the account ID using STS when permitted, and tests S3 bucket listing.
- Standalone portfolio files in `portfolio/`, plus a Windows AWS CLI deployment script.

## Architecture

```text
Browser (HTML/CSS/JavaScript)
        | Flask routes + CSRF protection + app-password login
        v
Flask application (app.py) ---- Boto3 ---- AWS credential provider chain
                                               |-- Amazon S3
                                               `-- AWS STS (account identity)
```

The browser communicates only with Flask. Boto3 calls S3 using the server-side identity. A required single-password login protects application routes; AWS credentials remain server-side. Object upload streams to S3; files are not written to the local `uploads/` directory. The portfolio in `portfolio/` is separate static HTML/CSS/JavaScript and does not need Flask.

## Project layout

```text
app.py                  Flask routes and Boto3 S3 operations
templates/              Dashboard, bucket, object, access, and learning pages
static/                 Dashboard styles and browser-side JavaScript
portfolio/              Standalone static portfolio for S3 hosting
deploy-portfolio.ps1    Windows AWS CLI deployment script
requirements.txt        Python dependencies
.env.example            Local configuration template (no AWS keys)
```

## Requirements

- Windows 10/11 and Python 3.10 or later.
- An AWS account and AWS CLI v2 (for credential setup and static deployment).
- Network access to AWS APIs. The UI also loads Font Awesome, Google Fonts, and Chart.js from their public CDNs.

## AWS setup

### Configure credentials

Install AWS CLI v2, open PowerShell, and configure a profile:

```powershell
aws configure
aws sts get-caller-identity
```

The application uses the standard AWS SDK credential provider chain, including the default shared credentials/config files, supported environment providers, and workload roles. To use a non-default profile, set `AWS_PROFILE` in the environment before starting the application. Prefer short-lived credentials or IAM Identity Center where available. Never put AWS access keys or secret keys in `.env`, source code, JavaScript, or a portfolio file.

### IAM permissions

Attach a narrowly scoped policy to the identity used by the app. The example below is a learning baseline: replace `YOUR_BUCKET_NAME` with the bucket(s) you intend to manage. `ListAllMyBuckets` and `CreateBucket` need account-level resource scope; the other actions are limited to the named bucket and its objects. Add the required bucket ARNs when working with multiple buckets.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListBucketsAndCreateBuckets",
      "Effect": "Allow",
      "Action": ["s3:ListAllMyBuckets", "s3:CreateBucket"],
      "Resource": "*"
    },
    {
      "Sid": "ManageNamedBucket",
      "Effect": "Allow",
      "Action": [
        "s3:ListBucket",
        "s3:ListBucketVersions",
        "s3:GetBucketLocation",
        "s3:GetBucketVersioning",
        "s3:GetBucketPublicAccessBlock",
        "s3:GetBucketPolicy",
        "s3:DeleteBucket",
        "s3:ListBucketMultipartUploads"
      ],
      "Resource": "arn:aws:s3:::YOUR_BUCKET_NAME"
    },
    {
      "Sid": "ManageNamedBucketObjects",
      "Effect": "Allow",
      "Action": [
        "s3:GetObject",
        "s3:PutObject",
        "s3:DeleteObject",
        "s3:AbortMultipartUpload",
        "s3:ListMultipartUploadParts"
      ],
      "Resource": "arn:aws:s3:::YOUR_BUCKET_NAME/*"
    },
    {
      "Sid": "ReadCallerIdentity",
      "Effect": "Allow",
      "Action": "sts:GetCallerIdentity",
      "Resource": "*"
    }
  ]
}
```

Review the current AWS IAM service-authorization reference and your organization's guardrails before use. If objects use SSE-KMS, separately grant only the needed KMS key permissions. You can omit bucket creation or deletion actions if those learning operations are not needed. The deployment script needs permission to upload objects and configure static website hosting (`s3:PutBucketWebsite`) on the dedicated site bucket; it does not change public access settings or bucket policies.

### Bucket naming and access notes

- Bucket names must follow AWS's lowercase naming rules and be globally unique within the AWS partition.
- New buckets retain AWS's default public-access protections; this app does not set ACLs or disable Block Public Access.
- Backend upload, listing, and management do not require a public bucket. Presigned URLs grant temporary access to a specific object.
- The Permissions page reads bucket-level configuration only. Account- and organization-level public access controls can also apply.

## Install and run on Windows

From the project directory in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env`. Set a random Flask session-signing key and a separate strong app password. These are application secrets, not AWS credentials.

```dotenv
AWS_REGION=ap-south-1
FLASK_SECRET_KEY=replace-with-a-random-secret
APP_PASSWORD=replace-with-a-strong-random-password
S3_BUCKET_NAME=
FLASK_COOKIE_SECURE=false
```

Generate two different secrets in PowerShell:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Copy the first value to `FLASK_SECRET_KEY` and the second to `APP_PASSWORD`. Keep `.env` private; it is ignored by Git. Do not use the example placeholder values or put AWS access keys in this file. `APP_PASSWORD` is required: without it, the application refuses requests with HTTP 503. Login sessions expire after eight hours.

Start the application:

```powershell
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) and enter the `APP_PASSWORD` you configured. The server binds to loopback and runs with Flask debug mode disabled. Keep it local unless you understand and configure the additional protections required for public access.

### Optional: temporary Cloudflare Quick Tunnel

A Quick Tunnel makes the app reachable from the public internet through a temporary `trycloudflare.com` URL. The app password still protects the application, but the login page is public, the URL is not an access-control mechanism, and this single-password login does not provide rate limiting. Do not use this for production or for sensitive AWS data. For ongoing access, use a named Cloudflare Tunnel with Cloudflare Access in front of the app.

1. Configure a unique, high-entropy `APP_PASSWORD` and `FLASK_SECRET_KEY` in `.env`.
2. Set `FLASK_COOKIE_SECURE=true` in `.env` because visitors connect to Cloudflare over HTTPS. This setting requires HTTPS; local HTTP sign-in will not retain a secure session cookie while it is enabled. Set it back to `false` for local-only HTTP use.
3. Install Cloudflare's CLI if needed:

   ```powershell
   winget install --id Cloudflare.cloudflared --exact
   ```

4. Start the Flask app in one PowerShell window:

   ```powershell
   .venv\Scripts\activate
   python app.py
   ```

5. In a second PowerShell window, start the temporary tunnel:

   ```powershell
   cloudflared tunnel --no-autoupdate --url http://127.0.0.1:5000
   ```

6. Open the `https://....trycloudflare.com` URL printed by `cloudflared`, then sign in with `APP_PASSWORD`.

The Quick Tunnel URL changes when restarted, has no uptime guarantee, and stops working when the tunnel process exits. Stop the tunnel with Ctrl+C when finished. Do not publish the tunnel URL or password.

## Using the application

1. Open **AWS Configuration** and confirm the credential provider and S3 connection status.
2. Create or select an S3 bucket on **S3 Buckets**.
3. Use **File Manager** to upload files, choose a storage class, search, preview, download, or delete objects.
4. Review **Permissions** for read-only bucket access settings and policy information.
5. Explore **Storage Classes** to compare use cases, retrieval behavior, duration minimums, and cost caveats.
6. Open **Portfolio Deployment** for the separate static site workflow.

Object uploads use a sanitized filename at the bucket root. An upload with the same filename replaces the current object. The application limits each multipart request to 100 MB total. Storage-class changes and object operations can incur AWS charges.

## Deploy the static portfolio to S3

The standalone site is in `portfolio/`. Replace the sample name, contact details, social links, skills, project text, and `resume.txt` before publishing. The resume is explicitly a placeholder.

### Use the included Windows script

1. Create a dedicated bucket in the AWS console or with the S3 Buckets page. The bucket must be in the region you will enter.
2. Configure AWS CLI credentials and ensure the identity has `s3:PutObject` and `s3:PutBucketWebsite` on that bucket.
3. From the project root, run:

   ```powershell
   .\deploy-portfolio.ps1
   ```

4. Enter the existing bucket name and region when prompted. The script uploads each `portfolio/` file with an explicit content type for HTML, CSS, JavaScript, and text files, sets `index.html` and `error.html` as the website documents, and prints the regional HTTP website endpoint. Other file extensions use `application/octet-stream`.
5. The script does **not** make the bucket public, set an ACL, attach a bucket policy, or alter any Block Public Access control. Configure access only after reviewing the data and your organization's policy.

### Static hosting and intentional public delivery

In the S3 console, open the dedicated bucket's **Properties → Static website hosting**, enable hosting, and set:

- Index document: `index.html`
- Error document: `error.html`

For direct anonymous website reads, S3 website hosting needs a deliberate public-read design. Review account-, organization-, and bucket-level Block Public Access controls first. If your policy permits public hosting, the following policy is an example to review and adapt; replace the bucket name and apply it yourself. Do not attach this policy to a bucket containing private data:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "PublicReadWebsiteObjects",
    "Effect": "Allow",
    "Principal": "*",
    "Action": "s3:GetObject",
    "Resource": "arn:aws:s3:::YOUR_PUBLIC_WEBSITE_BUCKET/*"
  }]
}
```

AWS will deny public reads while effective Block Public Access settings prohibit them. Do not disable protections casually. For a production HTTPS site, use CloudFront with a private S3 REST origin and Origin Access Control; configure the default root object and any custom error responses in CloudFront. S3 website endpoints are HTTP-only and do not support HTTPS.

## Troubleshooting

| Message or symptom | What to check |
|---|---|
| AWS credentials are not configured | Run `aws configure`, check the selected profile, or configure another supported credential provider. Restart Flask after environment changes. |
| Application returns HTTP 503 | Set a non-empty `APP_PASSWORD` in `.env` and restart Flask. |
| Login redirects back to the login page over a tunnel | Set `FLASK_COOKIE_SECURE=true` for the HTTPS tunnel, then restart Flask and sign in again. For local HTTP, set it to `false`. |
| Quick Tunnel URL is unreachable | Confirm Flask is running on `127.0.0.1:5000`, `cloudflared` is still running, and the URL is the latest one printed by `cloudflared`. Quick Tunnels are temporary and have no uptime guarantee. |
| Access denied / unable to list buckets | Confirm the identity and region, attach the required least-privilege S3 permissions, and check SCPs, permission boundaries, and bucket policies. |
| STS account identity unavailable | Grant `sts:GetCallerIdentity` if your environment requires it, and verify credentials. S3 can still work independently if only STS is unavailable. |
| Bucket name already in use | Bucket names are globally unique within an AWS partition; choose another name. |
| Bucket deletion says it is not empty | Remove current objects and, if versioning is or was enabled, all object versions and delete markers. This app deliberately does not permanently delete historical versions. |
| Presigned URL fails | URLs expire after five minutes. Generate a new one and verify the application's AWS identity can read the object. |
| Static website endpoint returns 403 | Confirm website hosting, index document, object upload, and intentional access configuration. Account-level Block Public Access may override bucket settings. |
| Website endpoint does not load over HTTPS | S3 website endpoints are HTTP-only. Configure CloudFront for HTTPS. |
| AWS charges are unexpected | Review S3 storage, retrieval, request, lifecycle transition, data-transfer, and incomplete multipart-upload costs in the AWS billing console. |

## Cost and security warnings

- S3, STS, storage, requests, retrievals, data transfer, and CloudFront may incur charges. Check current AWS regional pricing and billing alerts before experimenting.
- Archive storage classes may require restores and can have minimum storage durations, retrieval charges, and early-deletion charges. Intelligent-Tiering has monitoring and automation charges.
- The app can upload, overwrite, and delete real objects in the selected bucket. Use a dedicated learning bucket and do not upload sensitive data.
- Deleting an object in a versioned bucket usually adds a delete marker; old versions remain and may continue to cost money. Deleting a bucket requires all versions and delete markers to be removed first.
- Never publish AWS credentials, private files, or a real resume containing sensitive personal information in the static portfolio.
- Keep Block Public Access enabled unless public publishing is intentional and approved. Consider CloudFront with Origin Access Control for production hosting.
- The app requires a single shared `APP_PASSWORD`, but this is not a full identity or access-management system and has no built-in rate limiting. Anyone who can reach the app can attempt to sign in. For public or production access, use Cloudflare Access or equivalent authentication, rate limiting, a production WSGI server, and appropriate operational controls.
- The Flask development server is intended for learning and local use; it is not a production server. The Cloudflare Quick Tunnel is also for temporary experiments, not production hosting.
