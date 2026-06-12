#!/usr/bin/env python3
"""CDK app entry point for the AI Stock Trading Agent infrastructure."""

import aws_cdk as cdk

from stacks import (
    AuthStack,
    ApiStack,
    ComputeStack,
    DataStack,
    FrontendStack,
    MonitoringStack,
    SchedulerStack,
    SecretsStack,
)

app = cdk.App()

env = cdk.Environment(
    account=app.node.try_get_context("account"),
    region=app.node.try_get_context("region") or "eu-west-2",
)

# Foundation stacks (no inter-stack dependencies)
data_stack = DataStack(app, "AiStockTradingAgent-Data", env=env)
auth_stack = AuthStack(app, "AiStockTradingAgent-Auth", env=env)
secrets_stack = SecretsStack(app, "AiStockTradingAgent-Secrets", env=env)
frontend_stack = FrontendStack(app, "AiStockTradingAgent-Frontend", env=env)

# Compute stack depends on data and secrets
compute_stack = ComputeStack(
    app,
    "AiStockTradingAgent-Compute",
    data_stack=data_stack,
    secrets_stack=secrets_stack,
    env=env,
)

# API stack depends on auth, compute, and frontend (for CORS origin)
api_stack = ApiStack(
    app,
    "AiStockTradingAgent-Api",
    auth_stack=auth_stack,
    compute_stack=compute_stack,
    frontend_stack=frontend_stack,
    env=env,
)

# Scheduler depends on compute (targets Lambda functions)
scheduler_stack = SchedulerStack(
    app,
    "AiStockTradingAgent-Scheduler",
    compute_stack=compute_stack,
    env=env,
)

# Monitoring depends on compute (log groups and alarms for Lambdas)
monitoring_stack = MonitoringStack(
    app,
    "AiStockTradingAgent-Monitoring",
    compute_stack=compute_stack,
    env=env,
)

app.synth()
