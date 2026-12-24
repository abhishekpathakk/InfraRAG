# Spec Delta

## Purpose

Provides opt-in Terraform CloudWatch alarms and SNS/webhook notification routing for InfraRAG's deployed Lambda and API Gateway resources so AWS Ops Agent investigations can be triggered on operational failures without incurring unexpected charges.

## ADDED Requirements

### Requirement: Opt-in zero-cost-by-default provisioning
All AWS Ops Agent alarm, SNS topic, and webhook subscription resources in Terraform SHALL be gated by a boolean variable `enable_ops_agent` whose default value is `false`.

#### Scenario: Default Terraform plan creates zero Ops Agent resources
- **WHEN** Terraform is planned or applied with default variables (`enable_ops_agent = false`)
- **THEN** no Ops Agent CloudWatch alarms, SNS topics, or webhook subscriptions are created and zero incremental AWS Ops Agent charges can occur

### Requirement: Operational failure alarms when enabled
When `enable_ops_agent = true`, Terraform SHALL provision CloudWatch metric alarms covering `infrarag-ask` Lambda `Errors`, `infrarag-ask` Lambda `Duration` anomalies, and API Gateway `5XXError` counts, publishing alarm state transitions to a dedicated SNS topic.

#### Scenario: Alarms route to dedicated SNS topic
- **WHEN** `enable_ops_agent = true` and a configured threshold is breached
- **THEN** the CloudWatch alarm transitions to `ALARM` and publishes a notification to the InfraRAG Ops Agent SNS topic

### Requirement: Optional webhook endpoint subscription
When `enable_ops_agent = true` and `ops_agent_webhook_url` is non-empty, Terraform SHALL subscribe the HTTPS webhook endpoint to the Ops Agent SNS topic; when `ops_agent_webhook_url` is empty, no subscription is created.

#### Scenario: Empty webhook URL skips subscription
- **WHEN** `enable_ops_agent = true` and `ops_agent_webhook_url = ""`
- **THEN** the alarms and SNS topic are created without failing on an empty subscription endpoint
