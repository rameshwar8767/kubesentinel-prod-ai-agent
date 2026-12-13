---
doc_id: rb-node-003
title: EKS Node NotReady and Networking Runbook
access_scope: all-agents
failure_signature: NodeNotReady NetworkUnavailable DiskPressure
---

# Node NotReady & Subnet Routing Checks

## Symptoms
- Pods remain `Pending` with `FailedScheduling` or `NodeNotReady`.

## Verification Steps
1. Verify private subnet route table points `0.0.0.0/0` to the NAT Gateway or required VPC Endpoints (`ecr.api`, `ecr.dkr`, `s3`, `bedrock-runtime`).
2. Inspect AWS VPC CNI (`aws-node`) daemonset pods and IP exhaustion in private subnets.
