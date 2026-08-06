import boto3

from app.core.config import get_settings


def main() -> None:
    settings = get_settings()
    client = boto3.client(
        "s3",
        endpoint_url=f"{'https' if settings.minio_secure else 'http'}://{settings.minio_endpoint}",
        aws_access_key_id=settings.minio_access_key.get_secret_value(),
        aws_secret_access_key=settings.minio_secret_key.get_secret_value(),
    )
    if settings.minio_bucket not in [
        item["Name"] for item in client.list_buckets().get("Buckets", [])
    ]:
        client.create_bucket(Bucket=settings.minio_bucket)
    print(f"Bucket ready: {settings.minio_bucket}")


if __name__ == "__main__":
    main()
