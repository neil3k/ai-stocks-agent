"""Frontend stack: S3 bucket and CloudFront distribution for the web dashboard."""

from aws_cdk import CfnOutput, RemovalPolicy, Stack
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_s3 as s3
from constructs import Construct


class FrontendStack(Stack):
    """S3 bucket and CloudFront distribution for the frontend.

    Creates:
    - Private S3 bucket for static website assets (no public access)
    - CloudFront Origin Access Identity (OAI) for secure S3 access
    - CloudFront distribution with HTTPS-only viewer policy and TLS 1.2+
    - SPA-friendly error page routing (403/404 -> /index.html)

    Exposes:
    - distribution_domain_name: CloudFront domain for CORS config in api_stack

    Requirements: 15.5, 17.1
    """

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # Private S3 bucket for static assets — no public access
        self._bucket = s3.Bucket(
            self,
            "FrontendBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.RETAIN,
            auto_delete_objects=False,
        )

        # CloudFront Origin Access Identity for secure S3 access
        self._oai = cloudfront.OriginAccessIdentity(
            self,
            "OAI",
            comment="OAI for AI Stock Trading Agent frontend",
        )

        # Grant CloudFront OAI read access to S3 bucket
        self._bucket.grant_read(self._oai)

        # CloudFront distribution — HTTPS-only, TLS 1.2 minimum
        self._distribution = cloudfront.Distribution(
            self,
            "Distribution",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3Origin(
                    self._bucket,
                    origin_access_identity=self._oai,
                ),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
                allowed_methods=cloudfront.AllowedMethods.ALLOW_GET_HEAD,
                cached_methods=cloudfront.CachedMethods.CACHE_GET_HEAD,
            ),
            default_root_object="index.html",
            minimum_protocol_version=cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
            # SPA routing: serve index.html for 403/404 (S3 returns 403 for missing keys)
            error_responses=[
                cloudfront.ErrorResponse(
                    http_status=403,
                    response_http_status=200,
                    response_page_path="/index.html",
                ),
                cloudfront.ErrorResponse(
                    http_status=404,
                    response_http_status=200,
                    response_page_path="/index.html",
                ),
            ],
        )

        # Stack outputs
        CfnOutput(
            self,
            "DistributionDomainName",
            value=self._distribution.distribution_domain_name,
            description="CloudFront distribution domain name for CORS configuration",
        )

        CfnOutput(
            self,
            "BucketName",
            value=self._bucket.bucket_name,
            description="S3 bucket name for frontend static assets",
        )

    @property
    def distribution_domain_name(self) -> str:
        """CloudFront domain name for CORS configuration in api_stack."""
        return self._distribution.distribution_domain_name

    @property
    def distribution(self) -> cloudfront.Distribution:
        """The CloudFront distribution serving the frontend."""
        return self._distribution

    @property
    def bucket(self) -> s3.Bucket:
        """The S3 bucket containing static frontend assets."""
        return self._bucket
