# Lambda Layer - Python Dependencies

This directory contains the Python dependencies used by all Lambda functions.

## Building the Layer

Before deploying, install dependencies into the `python/` subdirectory:

```bash
pip install -r requirements.txt -t python/ --platform manylinux2014_x86_64 --only-binary=:all:
```

The `python/` directory structure is required by AWS Lambda layers.
Lambda automatically adds `/opt/python` to the Python path at runtime.

## Dependencies

See `requirements.txt` for the full list of packaged libraries.

## Deployment

CDK packages the `lambda_layer/` directory as-is via `Code.from_asset()`.
Ensure the `python/` folder is populated before running `cdk deploy`.
