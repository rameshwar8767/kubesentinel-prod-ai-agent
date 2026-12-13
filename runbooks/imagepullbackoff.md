---
doc_id: rb-imagepull-002
title: ImagePullBackOff and ECR Authentication Runbook
access_scope: all-agents
failure_signature: ImagePullBackOff ErrImagePull unauthorized
---

# ImagePullBackOff / ErrImagePull

## Symptoms
- Pod stays in `Pending` or `Waiting` with reason `ImagePullBackOff` or `ErrImagePull`.
- Events show `401 Unauthorized` or `manifest unknown` from Amazon ECR.

## Verification Steps
1. Check `list_namespace_events` for the exact image URI and registry error.
2. Verify EKS node IAM role has `AmazonEC2ContainerRegistryReadOnly` or imagePullSecrets are valid.
3. Confirm the CI pipeline pushed the immutable Git SHA tag to ECR before Argo CD synced.
