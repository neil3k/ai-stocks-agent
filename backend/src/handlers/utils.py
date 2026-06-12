"""Handler utilities for Lambda functions.

Provides common response formatting, error handling, and retry logic
for all API Gateway Lambda handlers.
"""

import json
import logging
import time
from functools import wraps
from typing import Any, Callable

import boto3

logger = logging.getLogger(__name__)

# Standard CORS headers for API Gateway responses
CORS_HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Authorization,Content-Type",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
}

# Retry configuration for transient errors
RETRY_CONFIG = {
    "max_retries": 3,
    "base_delay_ms": 100,
    "max_delay_ms": 5000,
    "backoff_multiplier": 2,
}

# DynamoDB error codes that are safe to retry
_RETRYABLE_ERROR_CODES = {
    "ProvisionedThroughputExceededException",
    "ThrottlingException",
    "InternalServerError",
    "ServiceUnavailable",
}


def build_response(status_code: int, body: dict | list) -> dict:
    """Create an API Gateway response.

    Args:
        status_code: HTTP status code.
        body: Response body to serialize as JSON.

    Returns:
        API Gateway response dict.
    """
    return {
        "statusCode": status_code,
        "headers": CORS_HEADERS,
        "body": json.dumps(body, default=str),
    }


def success_response(body: dict | list, status_code: int = 200) -> dict:
    """Create a successful API Gateway response."""
    return build_response(status_code, body)


def error_response(first, second: str = "", third=500) -> dict:
    """Create an error API Gateway response.

    Supports two calling conventions:
    - error_response(status_code: int, error_code: str, message: str)
    - error_response(error_code: str, message: str, status_code: int)

    Returns:
        API Gateway response dict.
    """
    if isinstance(first, int):
        status_code = first
        error_code = second
        message = third
    else:
        error_code = first
        message = second
        status_code = third if isinstance(third, int) else 500

    return {
        "statusCode": status_code,
        "headers": CORS_HEADERS,
        "body": json.dumps({"error": error_code, "message": message}),
    }


def get_path_parameter(event: dict, param_name: str) -> str | None:
    """Extract a path parameter from an API Gateway event."""
    path_params = event.get("pathParameters") or {}
    return path_params.get(param_name)


def get_query_parameter(
    event: dict, param_name: str, default: str | None = None
) -> str | None:
    """Extract a query string parameter from an API Gateway event."""
    query_params = event.get("queryStringParameters") or {}
    return query_params.get(param_name, default)


def get_user_id(event: dict) -> str:
    """Extract the authenticated user ID from the API Gateway event.

    Looks for the 'sub' claim in the Cognito authorizer context.
    Returns 'default' if no authorizer context is present.
    """
    try:
        claims = event["requestContext"]["authorizer"]["claims"]
        return claims.get("sub", "default")
    except (KeyError, TypeError):
        return "default"


def get_dynamodb_table(table_name: str):
    """Get a DynamoDB table resource."""
    dynamodb = boto3.resource("dynamodb")
    return dynamodb.Table(table_name)


def with_retry(func: Callable, **kwargs) -> Any:
    """Retry logic supporting both decorator and function-call modes.

    When called with only func (no kwargs): acts as a decorator that retries
    on transient DynamoDB ClientError codes.

    When called with kwargs (e.g. retryable_exceptions): executes func()
    immediately with retry logic.

    Args:
        func: The function to execute or wrap.
        **kwargs: Optional:
            retryable_exceptions: Tuple of exception types to retry on.

    Returns:
        Wrapped function (decorator mode) or result of func() (call mode).
    """
    from botocore.exceptions import ClientError

    max_retries = RETRY_CONFIG["max_retries"]
    base_delay_ms = RETRY_CONFIG["base_delay_ms"]
    max_delay_ms = RETRY_CONFIG["max_delay_ms"]
    backoff_multiplier = RETRY_CONFIG["backoff_multiplier"]
    retryable_exceptions = kwargs.get("retryable_exceptions", (ClientError,))

    if kwargs:
        # Function-call mode: execute immediately with retry
        last_exception = None
        delay_ms = base_delay_ms

        for attempt in range(max_retries + 1):
            try:
                return func()
            except retryable_exceptions as e:
                if isinstance(e, ClientError):
                    error_code = e.response.get("Error", {}).get("Code", "")
                    if error_code not in _RETRYABLE_ERROR_CODES:
                        raise
                last_exception = e
                if attempt < max_retries:
                    sleep_time = min(delay_ms, max_delay_ms) / 1000.0
                    logger.warning(
                        f"Attempt {attempt + 1}/{max_retries + 1} failed: {e}. "
                        f"Retrying in {sleep_time:.2f}s..."
                    )
                    time.sleep(sleep_time)
                    delay_ms *= backoff_multiplier
                else:
                    logger.error(
                        f"All {max_retries + 1} attempts failed. Last error: {e}"
                    )
            except Exception:
                raise

        raise last_exception  # type: ignore[misc]
    else:
        # Decorator mode: wrap function for later use
        @wraps(func)
        def wrapper(*args, **kw):
            last_exception = None
            delay_ms = base_delay_ms

            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kw)
                except ClientError as e:
                    error_code = e.response.get("Error", {}).get("Code", "")
                    if error_code not in _RETRYABLE_ERROR_CODES:
                        raise
                    last_exception = e
                    if attempt < max_retries:
                        sleep_time = min(delay_ms, max_delay_ms) / 1000.0
                        logger.warning(
                            f"Attempt {attempt + 1}/{max_retries + 1} failed "
                            f"with {error_code}. Retrying in {sleep_time:.2f}s..."
                        )
                        time.sleep(sleep_time)
                        delay_ms *= backoff_multiplier
                    else:
                        logger.error(
                            f"All {max_retries + 1} attempts failed. "
                            f"Last error: {e}"
                        )
                except Exception:
                    raise

            raise last_exception  # type: ignore[misc]

        return wrapper


def retry_on_timeout(
    func: Callable,
    max_retries: int = RETRY_CONFIG["max_retries"],
    base_delay_ms: int = RETRY_CONFIG["base_delay_ms"],
    max_delay_ms: int = RETRY_CONFIG["max_delay_ms"],
    backoff_multiplier: int = RETRY_CONFIG["backoff_multiplier"],
    retryable_exceptions: tuple = (Exception,),
) -> Any:
    """Execute a function with exponential backoff retry.

    Non-decorator form for use with lambdas and inline callables.
    Unlike with_retry, this does NOT filter by DynamoDB error codes.

    Args:
        func: Callable to execute (no arguments).
        max_retries: Maximum number of retry attempts.
        base_delay_ms: Initial delay between retries in milliseconds.
        max_delay_ms: Maximum delay between retries in milliseconds.
        backoff_multiplier: Multiplier for exponential backoff.
        retryable_exceptions: Tuple of exception types to retry on.

    Returns:
        Result of the function call.

    Raises:
        The last exception if all retries are exhausted.
    """
    last_exception = None
    delay_ms = base_delay_ms

    for attempt in range(max_retries + 1):
        try:
            return func()
        except retryable_exceptions as e:
            last_exception = e
            if attempt < max_retries:
                sleep_time = min(delay_ms, max_delay_ms) / 1000.0
                logger.warning(
                    f"Attempt {attempt + 1}/{max_retries + 1} failed: {e}. "
                    f"Retrying in {sleep_time:.2f}s..."
                )
                time.sleep(sleep_time)
                delay_ms *= backoff_multiplier
            else:
                logger.error(
                    f"All {max_retries + 1} attempts failed. Last error: {e}"
                )
        except Exception:
            raise

    raise last_exception  # type: ignore[misc]
