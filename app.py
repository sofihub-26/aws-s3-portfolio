import json
import hmac
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from mimetypes import guess_type
from urllib.parse import urlsplit

import boto3
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    NoCredentialsError,
    PartialCredentialsError,
)
from dotenv import load_dotenv
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.utils import secure_filename

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=100 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("FLASK_COOKIE_SECURE", "").lower() == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)
csrf = CSRFProtect(app)

AWS_REGION = os.getenv("AWS_REGION", "ap-south-1").strip() or "ap-south-1"
DEFAULT_BUCKET = os.getenv("S3_BUCKET_NAME", "").strip()
APP_PASSWORD = os.getenv("APP_PASSWORD", "")
STORAGE_CLASSES = {
    "STANDARD",
    "INTELLIGENT_TIERING",
    "STANDARD_IA",
    "ONEZONE_IA",
    "GLACIER_IR",
    "GLACIER",
    "DEEP_ARCHIVE",
}
STORAGE_CLASS_INFO = [
    {
        "value": "STANDARD",
        "name": "S3 Standard",
        "use": "Frequently accessed data and general-purpose workloads.",
        "availability": "Designed for 99.99% availability and 99.999999999% durability.",
        "retrieval": "Immediate; no retrieval fee.",
        "minimum": "No minimum storage duration.",
        "cost": "Higher storage cost than infrequent-access and archive tiers.",
    },
    {
        "value": "INTELLIGENT_TIERING",
        "name": "S3 Intelligent-Tiering",
        "use": "Data with unknown or changing access patterns.",
        "availability": "Designed for 99.9% availability in frequent and infrequent tiers.",
        "retrieval": "Immediate for frequent, infrequent, and archive-instant tiers.",
        "minimum": "No minimum storage duration; small objects may not be eligible for all tiers.",
        "cost": "Monitoring and automation charges apply; optional archive tiers have retrieval considerations.",
    },
    {
        "value": "STANDARD_IA",
        "name": "S3 Standard-IA",
        "use": "Long-lived data accessed less often but needed quickly.",
        "availability": "Designed for 99.9% availability across multiple Availability Zones.",
        "retrieval": "Milliseconds; per-GB retrieval charges apply.",
        "minimum": "30 days.",
        "cost": "Lower storage price, but retrieval and request charges apply.",
    },
    {
        "value": "ONEZONE_IA",
        "name": "S3 One Zone-IA",
        "use": "Re-creatable, infrequently accessed data that can tolerate one AZ.",
        "availability": "Stored in one Availability Zone; designed for 99.5% availability.",
        "retrieval": "Milliseconds; per-GB retrieval charges apply.",
        "minimum": "30 days.",
        "cost": "Lower storage price than Standard-IA; data can be lost if the AZ is destroyed.",
    },
    {
        "value": "GLACIER_IR",
        "name": "S3 Glacier Instant Retrieval",
        "use": "Rarely accessed archives that still need millisecond retrieval.",
        "availability": "Designed for 99.9% availability across multiple Availability Zones.",
        "retrieval": "Milliseconds; per-GB retrieval charges apply.",
        "minimum": "90 days.",
        "cost": "Low storage price with retrieval and request charges.",
    },
    {
        "value": "GLACIER",
        "name": "S3 Glacier Flexible Retrieval",
        "use": "Archives retrieved occasionally, with flexible retrieval times.",
        "availability": "Designed for 99.999999999% durability across multiple Availability Zones.",
        "retrieval": "Expedited, standard, or bulk retrieval; restore is required before download.",
        "minimum": "90 days.",
        "cost": "Low storage price; retrieval, request, and restore-copy charges may apply.",
    },
    {
        "value": "DEEP_ARCHIVE",
        "name": "S3 Glacier Deep Archive",
        "use": "Long-term retention with very rare access.",
        "availability": "Designed for 99.999999999% durability across multiple Availability Zones.",
        "retrieval": "Restore is required; typically hours (standard or bulk options).",
        "minimum": "180 days.",
        "cost": "Lowest storage price; restore, retrieval, and request charges may apply.",
    },
]


def s3_client(region=None):
    return boto3.client("s3", region_name=region or AWS_REGION)


def aws_error_message(error):
    if isinstance(error, (NoCredentialsError, PartialCredentialsError)):
        return "AWS credentials are not configured. Run `aws configure` or use an AWS CLI profile with the required permissions."
    if isinstance(error, ClientError):
        code = error.response.get("Error", {}).get("Code", "AWS error")
        known = {
            "AccessDenied": "AWS denied this operation. Check the IAM policy and bucket policy.",
            "BucketAlreadyExists": "That bucket name is already in use globally. Choose another name.",
            "BucketAlreadyOwnedByYou": "You already own a bucket with that name.",
            "NoSuchBucket": "The bucket no longer exists or is not accessible.",
            "NoSuchKey": "The object no longer exists in the selected bucket.",
            "BucketNotEmpty": "This bucket is not empty. Delete all objects and versions before deleting it.",
            "InvalidBucketName": "AWS rejected the bucket name. Use a valid globally unique name.",
            "NoSuchPublicAccessBlockConfiguration": "No bucket-level public access block is configured; account-level settings may still apply.",
            "NoSuchBucketPolicy": "No bucket policy is configured.",
        }
        return known.get(code, "AWS could not complete the request ({0}). Check the region, resource, and IAM permissions.".format(code))
    if isinstance(error, BotoCoreError):
        return "Could not connect to AWS. Check your network, AWS region, and credential provider configuration."
    logger.exception("Unexpected application operation failure", exc_info=error)
    return "The operation could not be completed. Check the application log for details."


def aws_failure(error, status=400):
    message = aws_error_message(error)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": False, "message": message}), status
    flash(message, "error")
    return None


def get_bucket_names(client=None):
    response = (client or s3_client()).list_buckets()
    return sorted(bucket["Name"] for bucket in response.get("Buckets", []))


def selected_bucket():
    bucket = session.get("selected_bucket") or DEFAULT_BUCKET
    if not bucket:
        return None
    try:
        if bucket in get_bucket_names():
            return bucket
    except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError):
        return None
    return None


def require_selected_bucket():
    bucket = selected_bucket()
    if not bucket:
        flash("Select an accessible S3 bucket before using the file manager.", "error")
        return None
    return bucket


def validate_object_key(key):
    return bool(
        key
        and len(key.encode("utf-8")) <= 1024
        and "\x00" not in key
        and "\\" not in key
        and not key.startswith("/")
        and not any(part == ".." for part in key.split("/"))
    )


def object_exists(client, bucket, key):
    if not validate_object_key(key):
        return False
    client.head_object(Bucket=bucket, Key=key)
    return True


def record_operation(label, detail):
    operations = session.get("recent_operations", [])
    operations.insert(
        0,
        {
            "action": label,
            "detail": detail,
            "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        },
    )
    session["recent_operations"] = operations[:8]


def bucket_region(client, bucket):
    location = client.get_bucket_location(Bucket=bucket).get("LocationConstraint")
    return location or "us-east-1"


def read_bucket_objects(client, bucket):
    objects = []
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        objects.extend(page.get("Contents", []))
    return objects


def bucket_is_empty(client, bucket):
    versioning = client.get_bucket_versioning(Bucket=bucket).get("Status")
    if versioning in {"Enabled", "Suspended"}:
        versions = client.list_object_versions(Bucket=bucket, MaxKeys=1)
        if versions.get("Versions") or versions.get("DeleteMarkers"):
            return False
    else:
        response = client.list_objects_v2(Bucket=bucket, MaxKeys=1)
        if response.get("Contents"):
            return False
    return True


def filename_extension(key):
    name = key.rsplit("/", 1)[-1]
    return os.path.splitext(name)[1].lower().lstrip(".") or "no extension"


def base_context(active_nav):
    return {
        "active_nav": active_nav,
        "selected_bucket": selected_bucket(),
        "aws_region": AWS_REGION,
    }


@app.context_processor
def inject_globals():
    return {
        "storage_classes": STORAGE_CLASS_INFO,
        "app_password_configured": bool(APP_PASSWORD),
        "authenticated": session.get("authenticated", False),
    }


@app.before_request
def require_app_password():
    if request.endpoint in {"login", "static"}:
        return None
    if not APP_PASSWORD:
        return (
            "APP_PASSWORD is not configured. Set a strong password in the server environment and restart.",
            503,
        )
    if not session.get("authenticated"):
        return redirect(url_for("login", next=request.full_path))
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    if not APP_PASSWORD:
        return (
            "APP_PASSWORD is not configured. Set a strong password in the server environment and restart.",
            503,
        )
    if session.get("authenticated"):
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        supplied = request.form.get("password", "")
        if hmac.compare_digest(supplied.encode("utf-8"), APP_PASSWORD.encode("utf-8")):
            session.clear()
            session["authenticated"] = True
            session.permanent = True
            destination = request.args.get("next", "")
            parsed_destination = urlsplit(destination)
            if (
                destination.startswith("/")
                and not destination.startswith(("//", "/\\"))
                and not parsed_destination.netloc
                and not parsed_destination.scheme
            ):
                return redirect(destination)
            return redirect(url_for("dashboard"))
        flash("Incorrect password. Try again.", "error")
    return render_template(
        "login.html",
        active_nav="",
        selected_bucket=None,
        aws_region=AWS_REGION,
    )


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.errorhandler(CSRFError)
def handle_csrf_error(error):
    return render_template(
        "error.html",
        message="The form security token is missing or expired. Reload the page and try again.",
        **base_context(""),
    ), 400


@app.errorhandler(404)
def handle_not_found(error):
    return render_template(
        "error.html",
        message="The requested page or object was not found.",
        **base_context(""),
    ), 404


@app.errorhandler(413)
def handle_too_large(error):
    message = "The upload exceeds the 100 MB request limit. Upload smaller files individually."
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": False, "message": message}), 413
    return render_template(
        "error.html",
        message=message,
        **base_context(""),
    ), 413


@app.errorhandler(500)
def handle_internal_error(error):
    logger.error("Unhandled application error", exc_info=error)
    return render_template(
        "error.html",
        message="An unexpected application error occurred. Check the server log for details.",
        **base_context(""),
    ), 500


@app.get("/")
def dashboard():
    context = base_context("overview")
    bucket_names = None
    objects = None
    dashboard_error = None
    region = None
    try:
        client = s3_client()
        bucket_names = get_bucket_names(client)
        chosen = session.get("selected_bucket") or DEFAULT_BUCKET
        if chosen not in bucket_names and bucket_names:
            chosen = bucket_names[0]
            session["selected_bucket"] = chosen
        elif chosen not in bucket_names:
            chosen = None
        if chosen:
            context["selected_bucket"] = chosen
            objects = read_bucket_objects(client, chosen)
            region = bucket_region(client, chosen)
    except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
        dashboard_error = aws_error_message(error)

    chart_objects = []
    file_types = {}
    storage_classes = {}
    total_bytes = 0
    if objects is not None:
        for item in objects:
            size = item.get("Size", 0)
            total_bytes += size
            chart_objects.append(
                {"name": item["Key"].rsplit("/", 1)[-1], "size": size}
            )
            extension = filename_extension(item["Key"])
            file_types[extension] = file_types.get(extension, 0) + 1
            storage_class = item.get("StorageClass", "STANDARD")
            storage_classes[storage_class] = storage_classes.get(storage_class, 0) + 1

    context.update(
        {
            "total_buckets": len(bucket_names) if bucket_names is not None else None,
            "total_objects": len(objects) if objects is not None else None,
            "total_bytes": total_bytes if objects is not None else None,
            "bucket_names": bucket_names or [],
            "bucket_region": region,
            "dashboard_error": dashboard_error,
            "chart_objects": sorted(
                chart_objects, key=lambda item: item["size"], reverse=True
            )[:10],
            "file_types": file_types,
            "class_counts": storage_classes,
            "recent_operations": session.get("recent_operations", []),
        }
    )
    return render_template("index.html", **context)


@app.get("/buckets")
def buckets_page():
    context = base_context("buckets")
    try:
        context["buckets"] = s3_client().list_buckets().get("Buckets", [])
        context["bucket_error"] = None
    except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
        context["buckets"] = []
        context["bucket_error"] = aws_error_message(error)
    try:
        context["regions"] = sorted(boto3.session.Session().get_available_regions("s3"))
    except BotoCoreError:
        context["regions"] = [AWS_REGION]
    context["regions"] = sorted(set(context["regions"] + [AWS_REGION, "us-east-1"]))
    return render_template("buckets.html", **context)


@app.post("/buckets/create")
def create_bucket():
    name = request.form.get("bucket_name", "").strip()
    region = request.form.get("region", "").strip()
    valid_name = (
        len(name) >= 3
        and len(name) <= 63
        and re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", name) is not None
        and ".." not in name
        and not re.search(r"\.-|-\.", name)
        and not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", name)
        and not name.startswith(("xn--", "sthree-", "amzn-s3-demo-"))
        and not name.endswith(("-s3alias", "--ol-s3", ".mrap", "--x-s3", "--table-s3"))
    )
    if not valid_name:
        flash("Use 3–63 lowercase letters, numbers, periods, and hyphens; start/end with a letter or number and avoid reserved patterns.", "error")
        return redirect(url_for("buckets_page"))

    available_regions = boto3.session.Session().get_available_regions("s3")
    if region not in available_regions:
        flash("Select a valid AWS region.", "error")
        return redirect(url_for("buckets_page"))
    try:
        client = s3_client(region)
        args = {"Bucket": name}
        if region != "us-east-1":
            args["CreateBucketConfiguration"] = {"LocationConstraint": region}
        client.create_bucket(**args)
        session["selected_bucket"] = name
        record_operation("Bucket created", name)
        flash("Bucket created. Names are globally unique within the AWS partition.", "success")
    except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
        aws_failure(error)
    return redirect(url_for("buckets_page"))


@app.post("/buckets/select")
def select_bucket():
    name = request.form.get("bucket_name", "").strip()
    try:
        if name not in get_bucket_names():
            flash("That bucket is not available in the current AWS account.", "error")
        else:
            session["selected_bucket"] = name
            flash("Selected bucket: {0}".format(name), "success")
    except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
        aws_failure(error)
    return redirect(url_for("buckets_page"))


@app.post("/buckets/delete")
def delete_bucket():
    name = request.form.get("bucket_name", "").strip()
    try:
        client = s3_client()
        if name not in get_bucket_names(client):
            flash("That bucket is not available in the current AWS account.", "error")
        elif not bucket_is_empty(client, name):
            flash("Bucket deletion is allowed only after all objects and versions are removed.", "error")
        else:
            client.delete_bucket(Bucket=name)
            if session.get("selected_bucket") == name:
                session.pop("selected_bucket", None)
            record_operation("Bucket deleted", name)
            flash("Empty bucket deleted.", "success")
    except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
        aws_failure(error)
    return redirect(url_for("buckets_page"))


@app.get("/objects")
def objects_page():
    context = base_context("objects")
    bucket = context["selected_bucket"]
    context.update({"objects": [], "object_error": None, "prefix": request.args.get("q", ""), "extension": request.args.get("extension", "").lower().lstrip(".")})
    if bucket:
        try:
            objects = read_bucket_objects(s3_client(), bucket)
            query = context["prefix"].casefold()
            extension = context["extension"]
            context["objects"] = [
                {
                    "key": item["Key"],
                    "size": item.get("Size", 0),
                    "modified": item.get("LastModified"),
                    "storage_class": item.get("StorageClass", "STANDARD"),
                    "extension": filename_extension(item["Key"]),
                }
                for item in objects
                if query in item["Key"].casefold()
                and (not extension or filename_extension(item["Key"]) == extension)
            ]
            context["extensions"] = sorted({filename_extension(item["Key"]) for item in objects})
        except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
            context["object_error"] = aws_error_message(error)
            context["extensions"] = []
    else:
        context["extensions"] = []
    return render_template("objects.html", **context)


@app.post("/objects/upload")
def upload_objects():
    bucket = require_selected_bucket()
    if not bucket:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"ok": False, "message": "Select an accessible bucket first."}), 400
        return redirect(url_for("objects_page"))
    files = request.files.getlist("files")
    storage_class = request.form.get("storage_class", "STANDARD")
    if storage_class not in STORAGE_CLASSES:
        message = "Select a valid S3 storage class."
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"ok": False, "message": message}), 400
        flash(message, "error")
        return redirect(url_for("objects_page"))
    uploads = [item for item in files if item and item.filename]
    if not uploads:
        flash("Choose at least one file to upload.", "error")
        return redirect(url_for("objects_page"))

    safe_uploads = []
    for item in uploads:
        safe_name = secure_filename(item.filename)
        if not safe_name or not validate_object_key(safe_name):
            message = "A file had an unsafe or empty filename; no files were uploaded."
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return jsonify({"ok": False, "message": message}), 400
            flash(message, "error")
            return redirect(url_for("objects_page"))
        safe_uploads.append((item, safe_name))

    client = s3_client()
    uploaded = []
    try:
        for item, safe_name in safe_uploads:
            content_type = item.mimetype or guess_type(safe_name)[0] or "application/octet-stream"
            extra_args = {"ContentType": content_type}
            if storage_class != "STANDARD":
                extra_args["StorageClass"] = storage_class
            client.upload_fileobj(item.stream, bucket, safe_name, ExtraArgs=extra_args)
            uploaded.append(safe_name)
    except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
        message = aws_error_message(error)
        if uploaded:
            message = "Uploaded {0} file(s) before the next upload failed. {1}".format(
                len(uploaded), message
            )
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"ok": False, "message": message}), 400
        flash(message, "error")
        return redirect(url_for("objects_page"))

    record_operation("Files uploaded", "{0} file(s) to {1}".format(len(uploaded), bucket))
    message = "Uploaded {0} file(s) to {1}.".format(len(uploaded), bucket)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "message": message}), 200
    flash(message, "success")
    return redirect(url_for("objects_page"))


@app.get("/objects/download")
def download_object():
    bucket = require_selected_bucket()
    key = request.args.get("key", "")
    if not bucket:
        return redirect(url_for("objects_page"))
    try:
        client = s3_client()
        if not object_exists(client, bucket, key):
            flash("Invalid object key.", "error")
            return redirect(url_for("objects_page"))
        url = client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": key, "ResponseContentDisposition": "attachment"},
            ExpiresIn=300,
        )
        return redirect(url)
    except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
        aws_failure(error)
        return redirect(url_for("objects_page"))


@app.post("/objects/view")
def view_object():
    bucket = require_selected_bucket()
    key = request.form.get("key", "")
    if not bucket:
        return redirect(url_for("objects_page"))
    try:
        client = s3_client()
        if not object_exists(client, bucket, key):
            flash("Invalid object key.", "error")
            return redirect(url_for("objects_page"))
        url = client.generate_presigned_url(
            "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=300
        )
        return redirect(url)
    except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
        aws_failure(error)
        return redirect(url_for("objects_page"))


@app.post("/objects/delete")
def delete_object():
    bucket = require_selected_bucket()
    key = request.form.get("key", "")
    if not bucket:
        return redirect(url_for("objects_page"))
    try:
        client = s3_client()
        if not object_exists(client, bucket, key):
            flash("Invalid object key.", "error")
        else:
            client.delete_object(Bucket=bucket, Key=key)
            record_operation("Object deleted", key)
            flash("Object deleted.", "success")
    except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
        aws_failure(error)
    return redirect(url_for("objects_page"))


@app.get("/permissions")
def permissions_page():
    context = base_context("permissions")
    context.update({"public_access": None, "policy": None, "permission_error": None})
    bucket = context["selected_bucket"]
    if bucket:
        client = s3_client()
        try:
            context["public_access"] = client.get_public_access_block(Bucket=bucket).get("PublicAccessBlockConfiguration", {})
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code", "")
            if code == "NoSuchPublicAccessBlockConfiguration":
                context["public_access"] = {}
            else:
                context["permission_error"] = aws_error_message(error)
        except (BotoCoreError, NoCredentialsError, PartialCredentialsError) as error:
            context["permission_error"] = aws_error_message(error)
        try:
            policy_response = client.get_bucket_policy(Bucket=bucket)
            context["policy"] = json.dumps(json.loads(policy_response["Policy"]), indent=2)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "NoSuchBucketPolicy":
                context["permission_error"] = aws_error_message(error)
        except (BotoCoreError, NoCredentialsError, PartialCredentialsError) as error:
            context["permission_error"] = aws_error_message(error)
    return render_template("permissions.html", **context)


@app.get("/storage-classes")
def storage_classes_page():
    return render_template("storage_classes.html", **base_context("storage"))


@app.get("/portfolio")
def portfolio_page():
    return render_template("portfolio.html", **base_context("portfolio"))


@app.get("/portfolio-deployment")
def portfolio_deployment_page():
    return render_template("deployment.html", **base_context("deployment"))


@app.get("/configuration")
def configuration_page():
    context = base_context("configuration")
    credentials_available = False
    account_id = None
    identity_error = None
    s3_status = "Not checked"
    s3_error = None
    try:
        credentials_available = boto3.Session().get_credentials() is not None
    except (BotoCoreError, NoCredentialsError, PartialCredentialsError) as error:
        identity_error = aws_error_message(error)

    if credentials_available:
        try:
            account_id = boto3.client("sts", region_name=AWS_REGION).get_caller_identity().get("Account")
        except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
            identity_error = aws_error_message(error)
        try:
            s3_client().list_buckets()
            s3_status = "Connected"
        except (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError) as error:
            s3_status = "Connection failed"
            s3_error = aws_error_message(error)
    else:
        s3_status = "Credentials unavailable"
        identity_error = identity_error or "Run `aws configure` or select a credential provider supported by the AWS SDK."
    context.update(
        {
            "credentials_available": credentials_available,
            "account_id": account_id,
            "identity_error": identity_error,
            "s3_status": s3_status,
            "s3_error": s3_error,
        }
    )
    return render_template("configuration.html", **context)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=False)
